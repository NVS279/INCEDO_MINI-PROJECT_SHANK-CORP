"""Phase 9 live resilience check (real models, DEV questions, no hosted calls in offline mode).

  python scripts/resilience_p9.py      # Ollama running
1. Concurrency: a document question (local LLM) starts; 3 s later an SQL question is asked on a
   second thread. Before P9 the API serialised whole answers, so SQL waited for the generation.
2. Cancellation: a document question is cancelled 6 s into generation; measures how long until the
   call returns and whether the heavy-model slot is free right after.
3. Low RAM: admission with a simulated 1 GB free refuses the LLM with "unavailable" (no crash).
Writes docs/experiments/p9_perf/resilience.json.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import yaml

from shank_assistant.app.container import build_answer_service, open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.core.resources import HeavyModelLock


def _dev(case_id: str) -> tuple[str, str]:
    data = yaml.safe_load((PROJECT_ROOT / "data/eval/golden_p5.yaml").read_text(encoding="utf-8"))
    c = next(c for c in data["cases"] if c["id"] == case_id and c["split"] == "dev")
    return str(c["question"]), str(c["persona"])


DOC_Q, DOC_WHO = _dev("G5-R039")  # multi-hop document question (local LLM, ~40-60 s)
SQL_Q, SQL_WHO = _dev("G5-D013")  # SQL question


def main() -> int:
    app = open_app()
    svc = build_answer_service(app, keep_alive=app.settings.generation.serve_keep_alive)
    out: dict[str, Any] = {}
    svc.ask(SQL_Q, SQL_WHO)  # load models; not measured

    # 1. SQL during generation
    res: dict[str, Any] = {}

    def doc() -> None:
        t = time.perf_counter()
        r = svc.ask(DOC_Q, DOC_WHO)
        res["doc"] = {"status": r.status, "s": round(time.perf_counter() - t, 2)}

    th = threading.Thread(target=doc)
    th.start()
    time.sleep(3)
    t = time.perf_counter()
    r = svc.ask(SQL_Q, SQL_WHO)
    res["sql_during_generation"] = {"status": r.status, "reason": r.reason,
                                    "s": round(time.perf_counter() - t, 3),
                                    "doc_still_running": th.is_alive()}  # fmt: skip
    th.join()
    out["concurrency"] = res

    # 2. cancellation mid-generation
    cancel = threading.Event()
    stages: list[tuple[str, float]] = []
    t0 = time.perf_counter()

    def prog(stage: str) -> None:
        stages.append((stage, round(time.perf_counter() - t0, 2)))
        if stage == "generating":
            threading.Timer(6.0, cancel.set).start()

    r = svc.ask(DOC_Q, DOC_WHO, progress=prog, cancel=cancel)
    returned = time.perf_counter() - t0
    gen_start = next((s for n, s in stages if n == "generating"), 0.0)
    out["cancel"] = {"status": r.status, "reason": r.reason, "stages": stages,
                     "returned_after_cancel_s": round(returned - gen_start - 6.0, 2),
                     "heavy_lock_free_after": not svc.lock.busy()}  # fmt: skip

    # 3. simulated low RAM: admission refuses, the answer is "unavailable", nothing crashes
    s = app.settings.resources
    svc.lock = HeavyModelLock(app.settings.lock_path, s.min_free_ram_gb, 5,
                              available_ram_gb=lambda: 1.0)  # fmt: skip
    svc.llm.unload()
    r = svc.ask(DOC_Q, DOC_WHO)
    out["low_ram"] = {"status": r.status, "reason": r.reason, "answer": r.answer[:120]}
    path = PROJECT_ROOT / "docs/experiments/p9_perf/resilience.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
