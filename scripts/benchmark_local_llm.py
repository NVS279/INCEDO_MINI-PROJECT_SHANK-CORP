"""Phase 0 local-LLM feasibility smoke benchmark via a RUNNING local Ollama server (loopback only).

Measures per model: cold load time, latency p50/max, generation tokens/s, peak Ollama process-tree
RSS, minimum system available RAM, and a deterministic grounded-answer score on 10 prompts.
Runs under the heavy-model admission lock and unloads the model afterwards (keep_alive=0).

Never downloads models (pull them yourself after approval). Example:
    python scripts/tasks.py bench-llm --model llama3 --est-ram-gb 5.5
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psutil
import yaml

from shank_assistant.core.classification import Classification
from shank_assistant.core.config import load_settings
from shank_assistant.core.resources import GB, HeavyModelLock
from shank_assistant.guardrails.egress import (
    EXTENSION_KEY,
    EgressPolicy,
    EgressRequest,
    GuardedTransport,
)

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = (
    "Answer ONLY from the context. Reply in one short sentence. If the context does not contain "
    "the answer, reply exactly: NOT IN CONTEXT."
)


class MemorySampler(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.peak_ollama_gb = 0.0
        self.min_avail_gb = psutil.virtual_memory().available / GB

    def run(self) -> None:
        while not self.stop.is_set():
            # Ollama serves models from a child runner (llama-server.exe on Windows), so sum the
            # whole tree: any process named ollama*/llama* (RSS = resident working set).
            rss = 0
            for p in psutil.process_iter(["name", "memory_info"]):
                name = (p.info["name"] or "").lower()
                if name.startswith(("ollama", "llama")) and p.info["memory_info"]:
                    rss += p.info["memory_info"].rss
            self.peak_ollama_gb = max(self.peak_ollama_gb, rss / GB)
            self.min_avail_gb = min(self.min_avail_gb, psutil.virtual_memory().available / GB)
            time.sleep(0.25)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--est-ram-gb", type=float, required=True)
    ap.add_argument("--num-ctx", type=int, default=2048)
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args()

    s = load_settings()
    base = s.providers["ollama"].base_url or "http://127.0.0.1:11434"
    ticket = EgressRequest("ollama", "benchmark", (Classification.INTERNAL,))
    client = httpx.Client(transport=GuardedTransport(EgressPolicy(s)), timeout=600)
    items = yaml.safe_load((ROOT / "data/eval/llm_smoke_prompts.yaml").read_text("utf-8"))["items"]
    lock = HeavyModelLock(s.data_path / s.resources.lock_file, s.resources.min_free_ram_gb, 30)
    results = []
    sampler = MemorySampler()
    with lock.admit(a.model, a.est_ram_gb):
        sampler.start()
        for it in items[: a.limit]:
            body = {
                "model": a.model,
                "stream": False,
                "keep_alive": "5m",
                "options": {"temperature": 0, "num_ctx": a.num_ctx, "num_predict": 64},
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {
                        "role": "user",
                        "content": f"Context:\n{it['context']}\n\nQ: {it['question']}",
                    },
                ],
            }
            t0 = time.perf_counter()
            r = client.post(f"{base}/api/chat", json=body, extensions={EXTENSION_KEY: ticket})
            r.raise_for_status()
            d = r.json()
            ans = d["message"]["content"].strip()
            ok = (
                ("not in context" in ans.lower())
                if it.get("refuse")
                else all(e.lower() in ans.lower() for e in it["expect"])
            )
            results.append(
                {
                    "id": it["id"],
                    "ok": ok,
                    "answer": ans[:200],
                    "latency_s": round(time.perf_counter() - t0, 2),
                    "load_s": round(d.get("load_duration", 0) / 1e9, 2),
                    "gen_tokens": d.get("eval_count"),
                    "tok_per_s": round(d["eval_count"] / (d["eval_duration"] / 1e9), 2)
                    if d.get("eval_duration")
                    else None,
                }
            )
            print(f"{it['id']} ok={ok} {results[-1]['latency_s']}s :: {ans[:80]}", flush=True)
        client.post(
            f"{base}/api/chat",
            json={"model": a.model, "messages": [], "keep_alive": 0},
            extensions={EXTENSION_KEY: ticket},
        )  # unload
        time.sleep(2)
        sampler.stop.set()
        sampler.join()
    lat = [r["latency_s"] for r in results]
    tps = [r["tok_per_s"] for r in results if r["tok_per_s"]]
    summary = {
        "model": a.model,
        "measured_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "n": len(results),
        "score": sum(r["ok"] for r in results),
        "cold_load_s": results[0]["load_s"] if results else None,
        "latency_p50_s": statistics.median(lat) if lat else None,
        "latency_max_s": max(lat) if lat else None,
        "tok_per_s_median": statistics.median(tps) if tps else None,
        "peak_ollama_rss_gb": round(sampler.peak_ollama_gb, 2),
        "min_system_available_gb": round(sampler.min_avail_gb, 2),
        "num_ctx": a.num_ctx,
        "results": results,
    }
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = s.data_path / "benchmarks" / f"llm_smoke_{a.model.replace(':', '_')}_{stamp}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
