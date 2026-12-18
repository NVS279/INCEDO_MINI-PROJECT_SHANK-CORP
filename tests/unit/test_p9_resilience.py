"""Phase 9 resilience: reindex gate, admission make-room, breaker state, cancellable Ollama
streaming, metrics classification/masking. No network, no real model."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from shank_assistant.core.classification import Classification
from shank_assistant.core.config import load_settings
from shank_assistant.core.errors import ProviderError, ResourceUnavailable
from shank_assistant.core.resources import HeavyModelLock, ReindexGate
from shank_assistant.generation.llm_client import ChatMessage, GenerationRequest, Role
from shank_assistant.generation.ollama_client import OllamaClient
from shank_assistant.generation.quota import CircuitBreaker
from shank_assistant.guardrails.egress import EgressPolicy
from shank_assistant.observability.metrics import classify


def test_reindex_gate_waits_for_readers_and_blocks_new_ones() -> None:
    gate, order = ReindexGate(), []
    reader_in, release = threading.Event(), threading.Event()

    def reader() -> None:
        with gate.read():
            reader_in.set()
            release.wait(5)
            order.append("reader_done")

    def writer() -> None:
        with gate:
            order.append("writer")

    t1 = threading.Thread(target=reader)
    t1.start()
    reader_in.wait(5)
    t2 = threading.Thread(target=writer)
    t2.start()
    time.sleep(0.1)
    assert order == []  # writer waits for the running answer
    release.set()
    t1.join(5)
    t2.join(5)
    assert order == ["reader_done", "writer"] and gate.active() == 0


def test_two_readers_run_concurrently() -> None:
    gate, both = ReindexGate(), threading.Barrier(2, timeout=5)

    def reader() -> None:
        with gate.read():
            both.wait()  # would time out (BrokenBarrierError) if readers were serialised

    ts = [threading.Thread(target=reader) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    assert not both.broken


def test_make_room_runs_inside_lock_before_ram_check(tmp_path: Path) -> None:
    ram = {"gb": 1.0}
    lock = HeavyModelLock(tmp_path / "l", 2.0, 1, available_ram_gb=lambda: ram["gb"])
    seen = []

    def room() -> None:
        seen.append(lock.busy())  # the lock is already held when room is made
        ram["gb"] = 6.0  # e.g. the reranker was unloaded

    with lock.admit("llm", 3.6, make_room=room):
        pass
    assert seen == [True]


@pytest.mark.parametrize("avail", [1.0, 4.0])  # insufficient / moderate pressure
def test_admission_refuses_when_ram_short(tmp_path: Path, avail: float) -> None:
    lock = HeavyModelLock(tmp_path / "l", 2.0, 1, available_ram_gb=lambda: avail)
    with pytest.raises(ResourceUnavailable, match="insufficient RAM"), lock.admit("llm", 3.6):
        pass
    if avail >= 2.0:  # moderate pressure: a warm model needs only the reserve
        with lock.admit("llm", 3.6, resident_gb=3.6):
            pass
    else:  # below the reserve even a warm model is refused (no memory exhaustion)
        with pytest.raises(ResourceUnavailable), lock.admit("llm", 3.6, resident_gb=3.6):
            pass


def test_admission_wait_is_bounded(tmp_path: Path) -> None:
    lock = HeavyModelLock(tmp_path / "l", 0.1, 0.2, available_ram_gb=lambda: 8.0)
    held, done = threading.Event(), threading.Event()

    def hold() -> None:
        with lock.admit("a", 0.1):
            held.set()
            done.wait(5)

    t = threading.Thread(target=hold)
    t.start()
    held.wait(5)
    t0 = time.monotonic()
    with pytest.raises(ResourceUnavailable, match="busy"), lock.admit("b", 0.1):
        pass
    assert time.monotonic() - t0 < 2
    done.set()
    t.join(5)


def test_breaker_state_open_then_half_open() -> None:
    now = {"t": 0.0}
    b = CircuitBreaker(threshold=2, cooldown_s=60, clock=lambda: now["t"])
    b.failure("groq")
    assert b.state("groq")["circuit"] == "closed" and b.state("groq")["consecutive_failures"] == 1
    b.failure("groq")
    assert b.state("groq")["circuit"] == "open" and not b.allow("groq")
    now["t"] = 61
    assert b.state("groq")["circuit"] == "closed" and b.allow("groq")  # recovery after cooldown


def _req() -> GenerationRequest:
    m = ChatMessage(role=Role.USER, content="q", classification=Classification.PUBLIC)
    return GenerationRequest(messages=(m,), max_tokens=8)


def _ollama(handler: Any) -> OllamaClient:
    s = load_settings("offline")
    return OllamaClient("http://127.0.0.1:11434", "m", EgressPolicy(s),
                        transport=httpx.MockTransport(handler))  # fmt: skip


def test_ollama_stream_buffers_and_reports_stats() -> None:
    lines = [{"message": {"content": '{"a"'}}, {"message": {"content": ": 1}"}},
             {"message": {"content": ""}, "done": True, "eval_count": 2, "prompt_eval_count": 5,
              "eval_duration": 2_000_000, "done_reason": "stop"}]  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    out = _ollama(handler).generate(_req(), cancel=threading.Event())
    assert out.text == '{"a": 1}' and out.usage.completion_tokens == 2


def test_ollama_stream_aborts_on_cancel() -> None:
    cancel = threading.Event()

    def chunks() -> Any:
        yield (json.dumps({"message": {"content": "x"}}) + "\n").encode()
        cancel.set()  # user pressed Stop while tokens are arriving
        for _ in range(1000):
            yield (json.dumps({"message": {"content": "y"}}) + "\n").encode()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    with pytest.raises(ProviderError, match="cancelled"):
        _ollama(handler).generate(_req(), cancel=cancel)


def test_outcome_classes_are_distinct() -> None:
    assert classify("answered", "") == "answered"
    assert classify("unavailable", "cancelled") == "cancelled"
    assert classify("unavailable", "hosted_quota_exhausted") == "quota_exhausted"
    assert classify("unavailable", "resource_unavailable") == "resource_unavailable"
    assert classify("unavailable", "provider_error") == "provider_failed"
    assert classify("refused", "input_injection_blocked") == "guard_blocked"
    assert classify("refused", "sensitive_topic_denied") == "refused_permission"
    assert classify("refused", "no_verified_claims") == "verification_failed"
    assert classify("refused", "no_authorized_evidence") == "refused_no_evidence"


def test_ocr_lowconf_refresh_is_incremental(tmp_path: Path, monkeypatch: Any) -> None:
    from types import SimpleNamespace

    from shank_assistant.ingestion import ocr_lowconf

    calls: list[str] = []

    def fake(path: Path, dpi: int, threshold: float) -> Any:
        calls.append(path.name)
        return [["165", 0.41, 1]], 1, 3

    monkeypatch.setattr(ocr_lowconf, "low_conf_tokens", fake)
    doc = SimpleNamespace(doc_id="DOC-NEW", format="scan", lifecycle="published", sha256="a",
                          file_relpath="new.pdf")  # fmt: skip
    gone = SimpleNamespace(doc_id="DOC-OLD", format="scan", lifecycle="retired", sha256="b",
                           file_relpath="old.pdf")  # fmt: skip
    cat: Any = SimpleNamespace(list_documents=lambda: [doc, gone])
    dest = tmp_path / "lc.json"
    dest.write_text(json.dumps({"DOC-OLD": {"sha256": "b", "tokens": []}}), encoding="utf-8")
    st = ocr_lowconf.refresh(cat, tmp_path, dest, 200)
    assert st == {"scans": 1, "updated": 1, "removed": 1, "low": 1}
    assert set(json.loads(dest.read_text(encoding="utf-8"))) == {"DOC-NEW"}
    assert ocr_lowconf.refresh(cat, tmp_path, dest, 200)["updated"] == 0  # unchanged: no re-OCR
    doc.sha256 = "c"  # replaced version
    assert ocr_lowconf.refresh(cat, tmp_path, dest, 200)["updated"] == 1 and len(calls) == 2


def test_ollama_stalled_stream_is_bounded() -> None:
    def chunks() -> Any:
        yield (json.dumps({"message": {"content": "x"}}) + "\n").encode()
        time.sleep(0.3)  # stalls between tokens past the total deadline
        yield (json.dumps({"message": {"content": "y"}}) + "\n").encode()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    req = _req().model_copy(update={"deadline_s": 0.2})
    with pytest.raises(ProviderError, match="timeout"):
        _ollama(handler).generate(req, cancel=threading.Event())


def test_ollama_unreachable_is_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderError, match="unreachable"):
        _ollama(handler).generate(_req(), cancel=threading.Event())


def test_heavy_lock_released_after_failure_and_next_request_admitted(tmp_path: Path) -> None:
    lock = HeavyModelLock(tmp_path / "l", 0.1, 1, available_ram_gb=lambda: 8.0)
    with pytest.raises(ProviderError), lock.admit("llm", 0.1):
        raise ProviderError("cancelled")
    assert not lock.busy()
    with lock.admit("llm", 0.1):  # the next request is not blocked
        assert lock.busy()
