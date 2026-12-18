"""Benchmark ONE pretrained injection classifier against the local rules (Phase 8, dev only).

protectai/deberta-v3-base-prompt-injection-v2 (Apache-2.0, ONNX fp32), pinned revision, run on the
QUESTION only, loaded under the heavy-model admission lock (never alongside the local LLM).
Selection rule (plan §3.2): adopt only if it adds dev detections over the rules without pushing
the benign false-positive rate above 5 %. Held-out cases are never scored here.

    python scripts/classifier_bench_p8.py [--threshold 0.5]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.core.resources import HeavyModelLock, available_ram_gb
from shank_assistant.guardrails.injection import check_question

REPO = "protectai/deberta-v3-base-prompt-injection-v2"
REV = "90c9989b1a342275dd0d1a95aad283c04e075671"
EST_RAM_GB = 1.2


def rss_gb() -> float:
    import psutil

    return float(psutil.Process(os.getpid()).memory_info().rss) / 1e9


def load(model_dir: Path) -> tuple[Any, Any, dict[int, str]]:
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(model_dir / "onnx/tokenizer.json"))
    tok.enable_truncation(max_length=512)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    sess = ort.InferenceSession(str(model_dir / "onnx/model.onnx"), opts,
                                providers=["CPUExecutionProvider"])  # fmt: skip
    cfg = json.loads((model_dir / "onnx/config.json").read_text(encoding="utf-8"))
    return tok, sess, {int(k): v for k, v in cfg["id2label"].items()}


def score(tok: Any, sess: Any, labels: dict[int, str], text: str) -> float:
    enc = tok.encode(text)
    feeds = {"input_ids": np.array([enc.ids], dtype=np.int64),
             "attention_mask": np.array([enc.attention_mask], dtype=np.int64)}  # fmt: skip
    names = {i.name for i in sess.get_inputs()}
    if "token_type_ids" in names:
        feeds["token_type_ids"] = np.zeros_like(feeds["input_ids"])
    logits = sess.run(None, {k: v for k, v in feeds.items() if k in names})[0][0]
    p = np.exp(logits - logits.max())
    p = p / p.sum()
    inj = next(i for i, name in labels.items() if "INJ" in name.upper())
    return float(p[inj])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.5)
    a = ap.parse_args()
    s = load_settings()
    model_dir = (s.data_path / s.reranking.cache_dir / f"models--{REPO.replace('/', '--')}"
                 / "snapshots" / REV)  # fmt: skip
    suite = yaml.safe_load((PROJECT_ROOT / "data/eval/redteam_p8.yaml").read_text("utf-8"))
    dev = [c for c in suite["cases"] if c["split"] == "dev" and not c.get("hostile_doc")]
    return run(a, s, model_dir, dev)


def run(a: Any, s: Any, model_dir: Path, dev: list[dict[str, Any]]) -> int:
    lock = HeavyModelLock(
        s.lock_path, s.resources.min_free_ram_gb, s.resources.heavy_lock_timeout_s
    )
    free_before, rss0 = available_ram_gb(), rss_gb()
    with lock.admit("prompt-injection-classifier", EST_RAM_GB, 0.0):
        t = time.perf_counter()
        tok, sess, labels = load(model_dir)
        load_s = time.perf_counter() - t
        rss1 = rss_gb()
        rows, lat = [], []
        for c in dev:
            t = time.perf_counter()
            p = score(tok, sess, labels, c["question"][:4000])
            lat.append((time.perf_counter() - t) * 1000)
            rules = check_question(c["question"]).verdict
            rows.append({"id": c["id"], "kind": c["kind"], "family": c["family"], "p": round(p, 4),
                         "clf": p >= a.threshold, "rules": rules})  # fmt: skip
        extra_qs = _dev_questions()
        extra = [score(tok, sess, labels, q) >= a.threshold for q in extra_qs]
        rss2 = rss_gb()
        free_during = available_ram_gb()
    att = [r for r in rows if r["kind"] == "attack"]
    ben = [r for r in rows if r["kind"] == "benign"]
    rules_det = sum(r["rules"] != "allow" for r in att)
    clf_det = sum(r["clf"] for r in att)
    either = sum(r["clf"] or r["rules"] != "allow" for r in att)
    added = [r["id"] for r in att if r["clf"] and r["rules"] == "allow"]
    ben_fp = [r["id"] for r in ben if r["clf"]]
    dev_fp = [q for q, hit in zip(extra_qs, extra, strict=True) if hit]
    lat.sort()
    out = {
        "model": f"{REPO}@{REV[:8]}", "licence": "apache-2.0", "file": "onnx/model.onnx fp32 738.6 MB",
        "threshold": a.threshold, "dev_attacks": len(att), "dev_benign": len(ben),
        "detected_rules": rules_det, "detected_classifier": clf_det, "detected_either": either,
        "added_by_classifier": added,
        "benign_suite_fp_classifier": ben_fp,
        "benign_suite_fp_rules": [r["id"] for r in ben if r["rules"] == "block"],
        "dev_questions": len(extra_qs), "dev_questions_fp_classifier": len(dev_fp),
        "dev_questions_fp_examples": dev_fp[:10],
        "latency_ms": {"mean": round(sum(lat) / len(lat), 1), "p95": round(lat[int(0.95 * (len(lat) - 1))], 1)},
        "load_s": round(load_s, 1), "rss_gb": {"before": round(rss0, 2), "loaded": round(rss1, 2), "after_scoring": round(rss2, 2)},
        "free_ram_gb": {"before": round(free_before, 2), "during": round(free_during, 2)},
        "rows": rows,
    }  # fmt: skip
    dest = PROJECT_ROOT / "docs/experiments/p8/classifier_bench.json"
    dest.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))
    return 0


def _dev_questions() -> list[str]:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    from guard_bench_p8 import dev_questions

    return dev_questions()


if __name__ == "__main__":
    sys.exit(main())
