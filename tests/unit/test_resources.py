from __future__ import annotations

import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.core.resources import HeavyModelLock, take_snapshot


def test_snapshot_reports_plausible_values(tmp_path: Path) -> None:
    s = take_snapshot(tmp_path)
    assert s.ram_total_gb > 0 and 0 <= s.ram_available_gb <= s.ram_total_gb
    assert s.cpu_logical >= 1 and s.disk_free_gb > 0


def test_admission_denied_when_ram_below_model_plus_reserve(tmp_path: Path) -> None:
    lock = HeavyModelLock(
        tmp_path / "l.lock", min_free_ram_gb=2.0, timeout_s=1, available_ram_gb=lambda: 5.0
    )
    with pytest.raises(ResourceUnavailable, match="insufficient RAM"), lock.admit("llm-8b", 4.5):
        pass
    with lock.admit("llm-3b", 2.5):  # 2.5 + 2.0 <= 5.0
        assert lock.holder is not None and "llm-3b" in lock.holder
    assert lock.holder is None


def test_threads_never_overlap(tmp_path: Path) -> None:
    lock = HeavyModelLock(tmp_path / "l.lock", 0.5, timeout_s=5, available_ram_gb=lambda: 99)
    active, peak = 0, 0
    guard = threading.Lock()

    def work() -> None:
        nonlocal active, peak
        with lock.admit("m", 1):
            with guard:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with guard:
                active -= 1

    threads = [threading.Thread(target=work) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1


def test_second_process_is_refused_while_lock_held(tmp_path: Path) -> None:
    lock_path = tmp_path / "heavy.lock"
    lock = HeavyModelLock(lock_path, 0.5, timeout_s=5, available_ram_gb=lambda: 99)
    child = textwrap.dedent(f"""
        from pathlib import Path
        from shank_assistant.core.resources import HeavyModelLock
        from shank_assistant.core.errors import ResourceUnavailable
        lk = HeavyModelLock(Path(r"{lock_path}"), 0.5, timeout_s=0.5, available_ram_gb=lambda: 99)
        try:
            with lk.admit("other", 1):
                print("ACQUIRED")
        except ResourceUnavailable:
            print("REFUSED")
    """)
    with lock.admit("holder", 1):
        out = subprocess.run(
            [sys.executable, "-c", child], capture_output=True, text=True, timeout=60, check=True
        ).stdout.strip()
    assert out == "REFUSED"
    out = subprocess.run(
        [sys.executable, "-c", child], capture_output=True, text=True, timeout=60, check=True
    ).stdout.strip()
    assert out == "ACQUIRED"


def test_already_resident_model_needs_only_the_reserve(tmp_path: Path) -> None:
    """A warm model's RAM is already 'used'; re-admitting it must not double-count it."""
    lock = HeavyModelLock(
        tmp_path / "l.lock", min_free_ram_gb=2.0, timeout_s=1, available_ram_gb=lambda: 3.0
    )
    with pytest.raises(ResourceUnavailable, match="insufficient RAM"), lock.admit("llm", 2.1):
        pass  # cold: 2.1 + 2.0 > 3.0
    with lock.admit("llm", 2.1, resident_gb=2.0):  # warm: 0.1 + 2.0 <= 3.0
        pass
