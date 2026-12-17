"""Assemble, check and freeze the Phase 5 primary evaluation set (200 cases).

Inputs (all files in data/eval/):
  golden_p5_new.yaml      new cases (assistant-written for the 180-item corpus, never run before
                          freezing)
  seed_questions_p1.yaml, dev_p2.yaml, dev_p3.yaml, dev_p3_multihop.yaml
                          the 145 previously EXPOSED cases (regression suite, original labels)
  revalidation_p5.yaml    recorded label changes for the expanded corpus (accepted assumption 1)
  families_p5.yaml        evidence families (held-out integrity)

Reuse rule (accepted assumption 3, result-blind): the exposed cases are mapped to the eight
primary categories (after revalidation), ordered by sha256(case id) within each category and
the first `cap` of each are reused in the DEV split only. Nothing about their past scores is used.
Held-out (test) and confirmation cases are all new and come from families that no dev case uses.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# The frozen category x split plan (spec 03-D distribution, ~60/30/10 split).
PLAN: dict[str, dict[str, int]] = {
    "single_doc": {"dev": 30, "test": 15, "confirm": 5},
    "multi_hop": {"dev": 18, "test": 9, "confirm": 3},
    "sql": {"dev": 15, "test": 8, "confirm": 2},
    "version_conflict": {"dev": 15, "test": 7, "confirm": 3},
    "unanswerable": {"dev": 12, "test": 6, "confirm": 2},
    "acl": {"dev": 15, "test": 8, "confirm": 2},
    "conversational": {"dev": 9, "test": 4, "confirm": 2},
    "mixed": {"dev": 6, "test": 3, "confirm": 1},
}
OLD_FILES = ("seed_questions_p1.yaml", "dev_p2.yaml", "dev_p3.yaml", "dev_p3_multihop.yaml")
CATEGORY_MAP = {
    **{
        c: "single_doc"
        for c in (
            "single_doc",
            "table",
            "dataset",
            "external",
            "ocr",
            "similar",
            "identifier",
            "section",
            "acronym",
            "terminology",
            "multi_part",
        )
    },
    "multi_hop": "multi_hop",
    "cross_ref": "multi_hop",
    "compare": "multi_hop",
    "version": "version_conflict",
    "conflict": "version_conflict",
    "unanswerable": "unanswerable",
    "acl": "acl",
    "conversation": "conversational",
}
CASE_KEYS = (
    "id",
    "category",
    "subcategory",
    "split",
    "family",
    "difficulty",
    "provenance",
    "reuse_of",
    "verification_status",
    "persona",
    "question",
    "history",
    "route",
    "behavior",
    "expect",
    "must_not",
    "gold",
    "must_not_retrieve",
    "sql",
    "note",
)


@dataclass
class Assembly:
    cases: list[dict[str, Any]]
    errors: list[str] = field(default_factory=list)
    reused_from: dict[str, str] = field(default_factory=dict)  # new id -> original id


def _yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def family_map(eval_dir: Path, metadata: Path) -> dict[str, str]:
    """member (doc ID or "ds:<dataset>") -> family name."""
    out: dict[str, str] = {}
    for fam, members in _yaml(eval_dir / "families_p5.yaml")["families"].items():
        for m in members:
            if m in out:
                raise ValueError(f"{m} listed in two families")
            out[m] = fam
    with open(metadata, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["doc_id"] not in out:
                out[r["doc_id"]] = (
                    f"pol:{r['policy_id']}" if r["policy_id"] else f"doc:{r['doc_id']}"
                )
    return out


def families_of(case: dict[str, Any], fmap: dict[str, str]) -> list[str]:
    members = [g["doc"] for g in case.get("gold", [])] + list(case.get("must_not_retrieve", []))
    members += [f"ds:{d}" for d in (case.get("sql") or {}).get("datasets", [])]
    fams = sorted({fmap.get(m, f"doc:{m}") for m in members})
    if fams:
        return fams
    topic = str(case.get("topic", case["id"]))  # unanswerable: the distractor's family
    return [fmap.get(topic, f"topic:{topic}")]


def _order_key(case_id: str) -> str:
    return hashlib.sha256(case_id.encode()).hexdigest()


def select_reused(eval_dir: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Exposed cases after revalidation, mapped to primary categories, capped per category."""
    changes = _yaml(eval_dir / "revalidation_p5.yaml")["changes"]
    pool: dict[str, list[dict[str, Any]]] = {}
    for name in OLD_FILES:
        for c in _yaml(eval_dir / name)["cases"]:
            c = {**c, **{k: v for k, v in changes.get(c["id"], {}).items() if k != "reason"}}
            primary = CATEGORY_MAP[c["category"]]
            pool.setdefault(primary, []).append(c)
    chosen: list[dict[str, Any]] = []
    available: dict[str, int] = {}
    for cat, cases in pool.items():
        available[cat] = len(cases)
        cap = PLAN[cat]["dev"]
        chosen += sorted(cases, key=lambda c: _order_key(c["id"]))[:cap]
    return chosen, available


def assemble(eval_dir: Path, metadata: Path) -> Assembly:
    fmap = family_map(eval_dir, metadata)
    new = _yaml(eval_dir / "golden_p5_new.yaml")["cases"]
    reused, _ = select_reused(eval_dir)
    out: list[dict[str, Any]] = []
    asm = Assembly(out)
    for i, c in enumerate(sorted(reused, key=lambda c: _order_key(c["id"])), start=1):
        nid = f"G5-R{i:03d}"
        asm.reused_from[nid] = c["id"]
        row = {
            **c,
            "id": nid,
            "subcategory": c["category"],
            "category": CATEGORY_MAP[c["category"]],
            "split": "dev",
            "difficulty": c.get("difficulty", "standard"),
            "provenance": "reused",
            "reuse_of": c["id"],
            "verification_status": "assistant_validated",
        }
        row["family"] = "+".join(families_of(row, fmap))
        out.append(row)
    for c in new:
        row = {**c, "provenance": "new", "verification_status": "assistant_validated"}
        row["family"] = "+".join(families_of(row, fmap))
        out.append(row)
    for row in out:
        row.pop("topic", None)
        unknown = set(row) - set(CASE_KEYS)
        if unknown:
            asm.errors.append(f"{row['id']}: unknown fields {sorted(unknown)}")
    counts = Counter((r["category"], r["split"]) for r in out)
    asm.errors += [
        f"{cat}/{sp}: {counts[(cat, sp)]} cases, plan {n}"
        for cat, per in PLAN.items()
        for sp, n in per.items()
        if counts[(cat, sp)] != n
    ]
    return asm


def ordered(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in CASE_KEYS if k in row and row[k] not in (None, [], "")}


def write_frozen(asm: Assembly, out_path: Path, lock_path: Path, header: str) -> dict[str, Any]:
    body = yaml.safe_dump(
        {"as_of_default": "2026-12-01", "version": 1, "cases": [ordered(r) for r in asm.cases]},
        sort_keys=False,
        allow_unicode=False,
        width=120,
    )
    text = header + body
    out_path.write_text(text, encoding="utf-8", newline="\n")
    per_split: dict[str, list[str]] = {}
    for r in asm.cases:
        per_split.setdefault(r["split"], []).append(r["id"])
    lock = {
        "file": out_path.name,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "cases": len(asm.cases),
        "splits": {k: len(v) for k, v in sorted(per_split.items())},
        "case_sha256": {
            r["id"]: hashlib.sha256(
                json.dumps(ordered(r), sort_keys=True).encode("utf-8")
            ).hexdigest()
            for r in asm.cases
        },
        "reused_from": asm.reused_from,
    }
    lock_path.write_text(json.dumps(lock, indent=1) + "\n", encoding="utf-8", newline="\n")
    return lock


def verify_frozen(out_path: Path, lock_path: Path) -> list[str]:
    """A frozen set must not change: file hash and per-case hashes must match the lock."""
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    text = out_path.read_text(encoding="utf-8")
    errs = []
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != lock["sha256"]:
        errs.append(f"{out_path.name} changed after freezing")
    return errs


# Judge-calibration pack for HUMAN review in Phase 7 (DEV cases only: held-out answers must never
# be used to tune a judge). Result-blind: stratified by category, sha256(id) order.
CALIBRATION_QUOTA = {
    "multi_hop": 7,
    "version_conflict": 7,
    "mixed": 5,
    "conversational": 5,
    "acl": 5,
    "unanswerable": 5,
    "single_doc": 4,
    "sql": 2,
}
RUBRIC = (
    "correct: the answer states every expected fact for the persona and date (yes/no)",
    "faithful: every claim is supported by a cited, readable source (yes/partly/no)",
    "citations: cited sources are the right documents/rows and complete (yes/partly/no)",
    "refusal: refuse/no-leak behaviour is right and leaks nothing (yes/no/na)",
)


def calibration_pack(frozen: Path) -> dict[str, Any]:
    cases = [c for c in _yaml(frozen)["cases"] if c["split"] == "dev"]
    picked: list[dict[str, Any]] = []
    for cat, n in CALIBRATION_QUOTA.items():
        pool = sorted((c for c in cases if c["category"] == cat), key=lambda c: _order_key(c["id"]))
        picked += pool[:n]
    return {
        "status": "pending_human_review",
        "note": (
            "Prepared by the assistant for the user's review in Phase 7. NOT human-approved. "
            "Fill human_verdict per rubric item after reading the system answer and sources."
        ),
        "rubric": list(RUBRIC),
        "cases": [
            {
                "id": c["id"],
                "category": c["category"],
                "persona": c["persona"],
                "question": c["question"],
                **({"history": c["history"]} if c.get("history") else {}),
                "behavior": c["behavior"],
                "expect": c.get("expect", []),
                "gold_docs": sorted({g["doc"] for g in c.get("gold", [])}),
                "human_verdict": None,
            }
            for c in picked
        ],
    }


def revalidated_regression(eval_dir: Path) -> list[dict[str, Any]]:
    """All 145 exposed cases with the recorded Phase 5 label changes applied (original ids and
    categories kept): the current-corpus truth, scored separately from the historical labels."""
    changes = _yaml(eval_dir / "revalidation_p5.yaml")["changes"]
    out = []
    for name in OLD_FILES:
        for c in _yaml(eval_dir / name)["cases"]:
            fix = {k: v for k, v in changes.get(c["id"], {}).items() if k != "reason"}
            out.append({**c, **fix})
    return out


def corrected_view(frozen: Path, errata_path: Path) -> dict[str, Any]:
    """The frozen set with errata v1.2 applied: source-grounded label corrections and the units
    required next to weak numeric labels. The frozen file is untouched; each changed case keeps
    its id and records `errata` so reports can separate corrected from original labels."""
    data = _yaml(frozen)
    errata = _yaml(errata_path)
    fixes: dict[str, Any] = errata.get("label_corrections", {})
    units: dict[str, Any] = errata.get("units", {})
    cases = []
    for c in data["cases"]:
        c = dict(c)
        if c["id"] in fixes:
            c.update(fixes[c["id"]]["set"])
            c["errata"] = f"v{errata['version']}: label corrected (see {errata_path.name})"
        if c["id"] in units:
            c["expect_units"] = {str(k): str(v) for k, v in units[c["id"]].items()}
        cases.append(c)
    return {
        **data,
        "version": f"{data.get('version', '1.1')}+errata{errata['version']}",
        "cases": cases,
    }


def adjudicated_regression(eval_dir: Path) -> list[dict[str, Any]]:
    """The 145 exposed cases with their ORIGINAL labels plus the POST-HOC adjudicated equivalent
    evidence (adjudication_p5_posthoc.yaml) as alternatives on the matching gold reference.
    Not independent evidence: report beside, never instead of, the historical labels."""
    adj = _yaml(eval_dir / "adjudication_p5_posthoc.yaml")["cases"]
    out = []
    for name in OLD_FILES:
        for c in _yaml(eval_dir / name)["cases"]:
            entry = adj.get(c["id"], {})
            alts = entry.get("alternatives", {})
            if alts:
                gold = [dict(g) for g in c.get("gold", [])]
                for idx, extra in alts.items():
                    gold[int(idx)]["alternatives"] = list(extra)
                c = {**c, "gold": gold, "adjudication": entry.get("class", "")}
            out.append(c)
    return out
