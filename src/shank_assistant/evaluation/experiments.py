"""Staged experiment orchestration (Phase 2): variants, isolation, aggregation, leaderboard.

An experiment YAML may list `variants` (name -> config overrides, applied on top of the shared
`overrides`). Each variant runs in its OWN Python process, sequentially:
  * the process peak working set is that variant's peak RAM (model + index + queries);
  * the embedding model is released when the process exits, before the next variant starts;
  * one variant failing (e.g. an input longer than the model limit) is recorded as
    `infeasible`/`failed` with the reason, never silently dropped.
Each variant evaluates on its isolated workspace (evaluation/workspace.py). Results are summarised
from the per-variant JSON files - numbers in reports and the leaderboard come only from code.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.core.config import PROJECT_ROOT, Settings, deep_merge, load_settings

DOCS = PROJECT_ROOT / "docs" / "experiments"
NL = "\n"


def load_experiment(path: Path) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    for key in ("id", "description", "dataset"):
        if key not in raw:
            raise ValueError(f"experiment {path} lacks {key}")
    return raw


def variant_overrides(raw: dict[str, Any], variant: str | None) -> dict[str, Any]:
    common = dict(raw.get("overrides") or {})
    if variant is None:
        return common
    variants = raw.get("variants") or {}
    if variant not in variants:
        raise ValueError(f"unknown variant {variant}; known: {sorted(variants)}")
    return deep_merge(common, variants[variant] or {})


def variant_settings(raw: dict[str, Any], variant: str | None) -> Settings:
    return load_settings(overrides=variant_overrides(raw, variant) or None)


def run_all(
    cfg_path: Path,
    mode: str,
    sample: int | None,
    only: list[str] | None,
    rebuild: bool,
    resume: bool = False,
) -> int:
    """Run every variant in a fresh subprocess, then aggregate. Returns the failure count."""
    raw = load_experiment(cfg_path)
    names = list((raw.get("variants") or {}).keys())
    if only:
        names = [n for n in names if n in only]
    failures = 0
    for name in names:
        cmd = [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "run_experiment.py"),
            str(cfg_path),
            "--mode",
            mode,
            "--variant",
            name,
        ]
        if sample:
            cmd += ["--sample", str(sample)]
        if rebuild:
            cmd.append("--rebuild")
        if resume:
            cmd.append("--resume")
        print(f"=== {raw['id']} / {name} ===", flush=True)
        res = subprocess.run(cmd, cwd=PROJECT_ROOT, check=False)  # noqa: S603 - own script
        failures += res.returncode != 0
    aggregate(raw, mode, sample)
    write_leaderboard()
    return failures


def _variant_file(exp_id: str, name: str, mode: str, sample: int | None) -> Path:
    suffix = f"_s{sample}" if sample else ""
    return DOCS / exp_id / f"{name}{suffix}_{mode}.json"


def record_failure(
    exp_id: str, name: str, mode: str, sample: int | None, status: str, reason: str
) -> None:
    p = _variant_file(exp_id, name, mode, sample)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"status": status, "reason": reason}, indent=1), encoding="utf-8")


def _row(name: str, data: dict[str, Any]) -> dict[str, Any]:
    if "summary" not in data:
        return {
            "variant": name,
            "status": data.get("status", "missing"),
            "reason": data.get("reason", ""),
        }
    s = data["summary"]
    r, run, lat = s["retrieval"], s["run"], s["latency_ms"]
    ws = run.get("workspace") or {}
    return {
        "variant": name,
        "status": "ok",
        "embedder": run["embedder"],
        "chunker": ws.get("chunker_version", ""),
        "contextual_prefix": run.get("contextual_prefix"),
        "cases": s["cases"],
        "gold_cases": r["cases_with_gold"],
        "recall@1": r["recall@1"],
        "recall@5": r["recall@5"],
        "recall@10": r["recall@10"],
        "hit@1": r["hit@1"],
        "hit@5": r["hit@5"],
        "mrr": r["mrr"],
        "ndcg@10": r["ndcg@10"],
        "gold_coverage": r["gold_coverage"]["value"],
        "by_category": r["by_category"],
        "leak_cases": s["leaks"]["cases_with_leak"],
        "reauth_dropped": s["leaks"]["reauth_dropped"],
        "retrieval_p50_ms": lat["retrieval_p50"],
        "retrieval_p95_ms": lat["retrieval_p95"],
        "cold_first_query_ms": run.get("cold_first_query_ms"),
        "chunks": ws.get("chunks"),
        "chunk_tokens_mean": ws.get("chunk_tokens_mean"),
        "chunk_tokens_max": ws.get("chunk_tokens_max"),
        "build_seconds": round((ws.get("chunk_seconds") or 0) + (ws.get("index_seconds") or 0), 1),
        "index_mb": round((ws.get("index_bytes") or 0) / 1e6, 2),
        "build_peak_rss_gb": ws.get("build_peak_rss_gb"),
        "eval_peak_rss_gb": run.get("process_peak_rss_gb"),
        "answers": s.get("answers"),
    }


def aggregate(raw: dict[str, Any], mode: str, sample: int | None) -> list[dict[str, Any]]:
    rows = []
    for name in raw.get("variants") or {}:
        f = _variant_file(raw["id"], name, mode, sample)
        data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"status": "missing"}
        rows.append(_row(name, data))
    out = DOCS / f"{raw['id']}_results{'_s' + str(sample) if sample else ''}_{mode}.json"
    out.write_text(
        json.dumps(
            {
                "experiment": raw["id"],
                "description": raw["description"],
                "mode": mode,
                "sample": sample,
                "variants": rows,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(results_table(rows))
    if not sample and mode == "retrieval":
        write_report(raw, rows)
    return rows


def _category_table(rows: list[dict[str, Any]]) -> str:
    ok = [r for r in rows if r["status"] == "ok"]
    cats = sorted({c for r in ok for c in r["by_category"]})
    lines = [
        "| Variant | " + " | ".join(f"{c} (n={ok[0]['by_category'][c]['n']})" for c in cats) + " |",
        "|" + "---|" * (len(cats) + 1),
    ]
    for r in ok:
        cells = [
            f"{r['by_category'][c]['hit@1']:.2f} / {r['by_category'][c]['mrr']:.2f}" for c in cats
        ]
        lines.append(f"| {r['variant']} | " + " | ".join(cells) + " |")
    return NL.join(lines)


def _paired_table(raw: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    """Each variant vs the experiment's reference (yaml `reference: exp_id/variant`)."""
    from shank_assistant.evaluation.compare import load_records, paired

    ref = str(raw.get("reference", "exp_002/baseline"))
    rexp, rvar = ref.split("/")
    rec_dir = PROJECT_ROOT / "var" / "experiments"
    ref_file = rec_dir / rexp / f"records_{rvar}_retrieval.jsonl"
    if not ref_file.is_file():
        return f"(reference {ref} not run)"
    base = load_records(ref_file)
    lines = [
        f"Paired vs `{ref}` (per-case difference, 10k bootstrap, 95 % CI; * = CI excludes 0):",
        "",
        "| Variant | MRR diff [CI] | R@5 diff [CI] | Hit@1 W/T/L |",
        "|---|---|---|---|",
    ]
    for r in rows:
        f = rec_dir / raw["id"] / f"records_{r['variant']}_retrieval.jsonl"
        if r["status"] != "ok" or not f.is_file() or f == ref_file:
            continue
        cand = load_records(f)
        m, k, h = (paired(base, cand, x) for x in ("rr", "recall@5", "hit@1"))

        def cell(d: dict[str, Any]) -> str:
            star = " *" if d["significant"] else ""
            return f"{d['mean_diff']:+.3f} [{d['ci95'][0]:+.3f}, {d['ci95'][1]:+.3f}]{star}"

        lines.append(
            f"| {r['variant']} | {cell(m)} | {cell(k)} | {h['wins']}/{h['ties']}/{h['losses']} |"
        )
    return NL.join(lines)


def write_report(raw: dict[str, Any], rows: list[dict[str, Any]]) -> Path:
    """docs/experiments/<id>.md: generated tables + the human conclusion from the YAML."""
    out = DOCS / f"{raw['id']}.md"
    body = [
        f"# {raw['id']} - {raw['description']}",
        "",
        "Generated by `evaluation/experiments.py` from `"
        + f"{raw['id']}_results_retrieval.json` (numbers are never typed). Dataset: "
        + ", ".join(raw["dataset"] if isinstance(raw["dataset"], list) else [raw["dataset"]])
        + ". Evidence-level metrics; latency = embed + search + re-authorization, warm.",
        "",
        "## Results",
        "",
        results_table(rows),
        "",
        "## Per category (hit@1 / MRR)",
        "",
        _category_table(rows),
        "",
        "## Significance",
        "",
        _paired_table(raw, rows),
        "",
        "## Conclusion",
        "",
        str(raw.get("conclusion", "(pending)")).strip(),
        "",
    ]
    out.write_text(NL.join(body), encoding="utf-8")
    return out


COLS = (
    ("variant", "Variant"),
    ("chunks", "Chunks"),
    ("recall@1", "R@1"),
    ("recall@5", "R@5"),
    ("recall@10", "R@10"),
    ("mrr", "MRR"),
    ("ndcg@10", "nDCG@10"),
    ("gold_coverage", "Gold cov."),
    ("retrieval_p50_ms", "p50 ms"),
    ("retrieval_p95_ms", "p95 ms"),
    ("build_seconds", "Build s"),
    ("eval_peak_rss_gb", "Peak GB"),
    ("index_mb", "Index MB"),
    ("leak_cases", "Leaks"),
)


def results_table(rows: list[dict[str, Any]]) -> str:
    lines = ["| " + " | ".join(h for _, h in COLS) + " |", "|" + "---|" * len(COLS)]
    for r in rows:
        if r["status"] != "ok":
            lines.append(f"| {r['variant']} | **{r['status']}**: {r.get('reason', '')[:120]} |")
            continue
        lines.append("| " + " | ".join(str(r.get(k, "")) for k, _ in COLS) + " |")
    return "\n".join(lines)


def write_leaderboard() -> Path:
    """docs/experiments/LEADERBOARD.md from every full-dev retrieval results file (generated)."""
    rows = []
    for f in sorted(DOCS.glob("exp_*_results_retrieval.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for r in data["variants"]:
            if r["status"] == "ok":
                rows.append({**r, "variant": f"{data['experiment']}/{r['variant']}"})
    rows.sort(key=lambda r: (-r["mrr"], -r["recall@5"], r["retrieval_p95_ms"]))
    body = [
        "# Retrieval leaderboard (generated by `evaluation/experiments.py` - do not edit)",
        "",
        "Full development set, retrieval only, sorted by MRR then Recall@5 then p95 latency. "
        "Evidence-level metrics (spec 03-D); compare rows only on the same dataset version. "
        "Screening (sampled) runs are excluded. Interpretation: docs/EXPERIMENTS.md.",
        "",
        results_table(rows),
        "",
    ]
    out = DOCS / "LEADERBOARD.md"
    out.write_text("\n".join(body), encoding="utf-8")
    return out
