"""Sample RAM while an evaluation runs (Phase 7 measurement aid; read-only, no side effects).

Usage: python scripts/ram_sampler.py OUT.json [--interval 2] [--stop-file PATH]
Records min system available RAM, peak RSS of the Ollama process tree and of python eval
processes, every `interval` seconds, until the stop file exists (or Ctrl+C).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import psutil


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--stop-file", default="var/ram_sampler.stop")
    ns = ap.parse_args()
    stop = Path(ns.stop_file)
    stop.unlink(missing_ok=True)
    gb = 1024**3
    peak = {"min_available_gb": 99.0, "ollama_rss_gb": 0.0, "python_rss_gb": 0.0, "samples": 0}
    try:
        while not stop.exists():
            vm = psutil.virtual_memory()
            oll = py = 0.0
            for p in psutil.process_iter(["name", "memory_info"]):
                name = (p.info["name"] or "").lower()
                rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
                if name.startswith(("ollama", "llama-server")):  # P7A: runner is llama-server.exe
                    oll += rss
                elif name.startswith("python"):
                    py = max(py, rss)
            peak["min_available_gb"] = min(peak["min_available_gb"], vm.available / gb)
            peak["ollama_rss_gb"] = max(peak["ollama_rss_gb"], oll / gb)
            peak["python_rss_gb"] = max(peak["python_rss_gb"], py / gb)
            peak["samples"] += 1
            Path(ns.out).write_text(
                json.dumps({k: round(v, 2) for k, v in peak.items()}), encoding="utf-8"
            )
            time.sleep(ns.interval)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
