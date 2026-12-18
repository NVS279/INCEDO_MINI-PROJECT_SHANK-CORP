"""Resource snapshot and the process-wide heavy-model admission lock.

Only ONE heavy model (local LLM, reranker, Whisper, vision) may be active at a time across all
threads AND processes on this machine. The lock is two-layered:
  * a threading.Lock for threads in this process;
  * an OS file lock (msvcrt on Windows, fcntl elsewhere) for other processes (API + batch jobs).
Admission additionally requires `available RAM >= estimated model RAM + reserve`, otherwise the
caller gets ResourceUnavailable (queue/degrade) instead of pushing Windows into paging.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import psutil

from shank_assistant.core.errors import ResourceUnavailable

GB = 1024**3


@dataclass(frozen=True)
class ResourceSnapshot:
    ram_total_gb: float
    ram_available_gb: float
    ram_percent_used: float
    swap_used_gb: float
    disk_free_gb: float
    cpu_logical: int
    cpu_physical: int | None
    process_rss_gb: float


def take_snapshot(disk_path: Path | str = ".") -> ResourceSnapshot:
    vm = psutil.virtual_memory()
    return ResourceSnapshot(
        ram_total_gb=round(vm.total / GB, 2),
        ram_available_gb=round(vm.available / GB, 2),
        ram_percent_used=vm.percent,
        swap_used_gb=round(psutil.swap_memory().used / GB, 2),
        disk_free_gb=round(psutil.disk_usage(str(disk_path)).free / GB, 1),
        cpu_logical=psutil.cpu_count(logical=True) or 0,
        cpu_physical=psutil.cpu_count(logical=False),
        process_rss_gb=round(psutil.Process().memory_info().rss / GB, 3),
    )


def _try_lock_file(fh: IO[bytes]) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock_file(fh: IO[bytes]) -> None:
    if sys.platform == "win32":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


class HeavyModelLock:
    """Cross-thread + cross-process admission control for heavy models."""

    _thread_lock = threading.Lock()  # shared by all instances in this process

    def __init__(
        self,
        lock_path: Path,
        min_free_ram_gb: float,
        timeout_s: float,
        available_ram_gb: Callable[[], float] | None = None,
        poll_s: float = 0.05,
    ) -> None:
        self._path = lock_path
        self._reserve = min_free_ram_gb
        self._timeout = timeout_s
        self._available = available_ram_gb or (lambda: psutil.virtual_memory().available / GB)
        self._poll = poll_s
        self.holder: str | None = None

    def busy(self) -> bool:
        """True while another heavy job in this process holds the lock (for "queued" progress)."""
        return self._thread_lock.locked()

    @contextmanager
    def admit(
        self,
        model_name: str,
        estimated_ram_gb: float,
        resident_gb: float = 0.0,
        make_room: Callable[[], object] | None = None,
    ) -> Iterator[None]:
        """Admit one heavy job. `resident_gb`: RAM the model already holds (kept warm), which
        `available` already excludes, so only `estimated - resident` more is needed + reserve.
        `make_room` (P9) runs AFTER the lock is held and before the RAM check, so unloading another
        model can never race with a job that is still using it."""
        deadline = time.monotonic() + self._timeout
        if not self._thread_lock.acquire(timeout=self._timeout):
            raise ResourceUnavailable(f"heavy-model lock busy (thread) for {model_name}")
        fh: IO[bytes] | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self._path, "a+b")  # noqa: SIM115 - held for the lock's lifetime
            while not _try_lock_file(fh):
                if time.monotonic() >= deadline:
                    raise ResourceUnavailable(f"heavy-model lock busy (process) for {model_name}")
                time.sleep(self._poll)
            try:
                if make_room is not None:
                    make_room()
                need = max(0.0, estimated_ram_gb - resident_gb) + self._reserve
                have = self._available()
                if have < need:
                    raise ResourceUnavailable(
                        f"insufficient RAM for {model_name}: need {need:.2f} GB, have {have:.2f} GB"
                    )
                self.holder = f"{model_name} pid={os.getpid()}"
                yield
            finally:
                self.holder = None
                _unlock_file(fh)
        finally:
            if fh is not None:
                fh.close()
            self._thread_lock.release()


def available_ram_gb() -> float:
    """System-wide available RAM now (GB)."""
    return float(psutil.virtual_memory().available / GB)


def ollama_tree_rss_gb() -> float:
    """Measured resident memory (GB) of all ollama*/llama* processes (server + model runner)."""
    rss = 0
    for p in psutil.process_iter(["name", "memory_info"]):
        name = (p.info["name"] or "").lower()
        if name.startswith(("ollama", "llama")) and p.info["memory_info"]:
            rss += p.info["memory_info"].rss
    return rss / GB


class MemorySampler(threading.Thread):
    """Background sampler: peak RSS of the Ollama process tree + minimum system available RAM.

    Ollama serves models from a child runner (llama-server.exe on Windows), so the whole tree is
    summed: any process named ollama*/llama* (RSS = resident working set). Used by the LLM
    benchmark and the evaluation runner so RAM numbers are measured, never estimated.
    """

    def __init__(self, interval_s: float = 0.25, track_ollama: bool = True) -> None:
        # track_ollama=False for retrieval-only runs: walking the Windows process list every
        # 250 ms stalled the query thread (Phase 2: 300-600 ms p95 spikes in re-authorization).
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.interval_s = interval_s
        self.track_ollama = track_ollama
        self.peak_ollama_gb = 0.0
        self.min_avail_gb = psutil.virtual_memory().available / GB

    def run(self) -> None:
        while not self.stop.is_set():
            if self.track_ollama:
                self.peak_ollama_gb = max(self.peak_ollama_gb, ollama_tree_rss_gb())
            self.min_avail_gb = min(self.min_avail_gb, psutil.virtual_memory().available / GB)
            time.sleep(self.interval_s)


class ReindexGate:
    """Readers-writer gate (P9): many answers may run at once (`read()`), but a reindex (`with
    gate:`) waits for running answers and blocks new ones while the vector store is swapped.
    Heavy-model exclusivity is NOT this gate's job: `HeavyModelLock` serialises reranking and
    local generation, so lightweight SQL/directory answers no longer queue behind an LLM call."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer = False

    @contextmanager
    def read(self) -> Iterator[None]:
        with self._cond:
            while self._writer:
                self._cond.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._cond:
                self._readers -= 1
                self._cond.notify_all()

    def __enter__(self) -> ReindexGate:
        with self._cond:
            while self._writer:
                self._cond.wait()
            self._writer = True  # new readers wait from here on
            while self._readers:
                self._cond.wait()
        return self

    def __exit__(self, *exc: object) -> None:
        with self._cond:
            self._writer = False
            self._cond.notify_all()

    def active(self) -> int:
        return self._readers
