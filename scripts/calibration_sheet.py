"""Human review sheet for the 40-case judge-calibration pack (Phase 7).

Usage: python scripts/calibration_sheet.py RUN [PACK.yaml]
Writes var/review/judge_calibration_<RUN>.md (git-ignored: it quotes confidential synthetic
sources). For each case: question, persona, expected behaviour/values, gold snippets, the
system's answer, its cited quotes, the deterministic score and (if present) the judge verdict.
The reviewer records verdicts in data/eval/judge_calibration_p7.yaml (human_verdict per case).
"""

from __future__ import annotations

import json
import sys
from typing import Any

import yaml

from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.p7_eval import load_checkpoint

HOW = """## How to review (about 1-2 minutes per case)
1. Read the question and the **expected** values / gold snippets (what the evaluation team wrote).
2. Read the **system answer** and its **cited quotes**. Open the cited document in the app if a
   quote looks out of context (the citation viewer highlights the exact span).
3. Decide, per rubric item, and write it under `human_verdict` for that id in
   `data/eval/judge_calibration_p7.yaml`, e.g.
   `human_verdict: {correct: yes, faithful: yes, citations: yes, refusal: na, note: ""}`
   - correct: every expected fact is stated for this persona/date (partial facts = no, note it)
   - faithful: every statement is supported by a cited quote (yes / partly / no)
   - citations: the cited documents/rows are the right ones and complete (yes / partly / no)
   - refusal: for refuse cases, it refused (or gave a cited correction of a false premise) and
     revealed nothing protected (yes / no / na)
4. If the EXPECTED label itself looks wrong, do not change it: write `label_issue: "..."`.
Priority subset if time is short: the cases marked **[priority]** (multi-hop, numerical,
refusal and version cases).
"""


def _priority_order(
    items: list[dict[str, Any]], cases: dict[str, Any], recs: dict[str, Any]
) -> tuple[list[dict[str, Any]], set[str]]:
    """Priority subset (<= 18): failures/refusals first, then one case per key category."""
    pri: list[str] = []
    for it in items:
        r = recs.get(it["id"])
        if r and r["outcome"] not in ("correct", "correct_refusal"):
            pri.append(it["id"])
    for cat in ("multi_hop", "version_conflict", "unanswerable", "acl", "mixed", "sql",
                "single_doc", "conversational"):  # fmt: skip
        picked = [
            it["id"] for it in items if cases[it["id"]].category == cat and it["id"] not in pri
        ]
        pri += picked[:2]
    pri = pri[:18]
    first = [it for i in pri for it in items if it["id"] == i]
    return first + [it for it in items if it["id"] not in pri], set(pri)


def main() -> int:
    run = sys.argv[1]
    s = load_settings()
    # optional 2nd arg: pack file under data/eval (default: the Phase 7 40-case pack)
    pack_file = sys.argv[2] if len(sys.argv) > 2 else "judge_calibration_p7.yaml"
    pack = yaml.safe_load((PROJECT_ROOT / "data/eval" / pack_file).read_text("utf-8"))
    cases = {c.id: c for c in load_golden(PROJECT_ROOT / "data/eval/golden_p5_v1_2.yaml").cases}
    recs = load_checkpoint(s.data_path / "eval_p7" / f"{run}.jsonl")
    verdicts: dict[str, Any] = {}
    for jpath in sorted((PROJECT_ROOT / "docs/experiments/p7").glob(f"{run}__judge_*.json")):
        verdicts.update(json.loads(jpath.read_text("utf-8"))["verdicts"])
    order, priority = _priority_order(pack["cases"], cases, recs)
    out = [
        f"# Judge-calibration review sheet - run `{run}`",
        "",
        "Status: **awaiting human review** (nothing here is human-approved).",
        "",
        HOW,
        f"## Review first: {len(priority)} priority cases (sections 1-{len(priority)})",
        "Chosen deterministically: every case the system got wrong or refused, then one per "
        "category (multi-hop, version, refusal/ACL, numeric, mixed), up to 18. The rest of the 40 "
        "follow; review them when you have time.",
        "",
        "| # | Case | Category | Automated verdict | Your verdict (fill in YAML) |",
        "|---|---|---|---|---|",
    ]
    for n, item in enumerate(order, start=1):
        r = recs.get(item["id"])
        out.append(
            f"| {n} | {item['id']} | {cases[item['id']].category} | "
            f"{r['outcome'] if r else 'not run'} | |"
        )
    out.append("")
    for i, item in enumerate(order, start=1):
        c, r = cases[item["id"]], recs.get(item["id"])
        tag = " [priority]" if item["id"] in priority else ""
        out += [
            f"## {i}. {c.id} - {c.category}{tag}",
            "",
            f"- **Persona:** {c.persona}  **Expected behaviour:** {c.behavior}",
            f"- **Question:** {c.question}",
        ]
        if c.history:
            out.append(f"- **Earlier turns:** {' / '.join(c.history)}")
        out.append(f"- **Expected answer (values):** {', '.join(c.expect) or '-'}")
        for g in c.gold:
            out.append(f"- **Relevant evidence ({g.doc}):** {g.contains[:300]}")
        if r is None:
            out += ["- **System answer:** (not run)", ""]
            continue
        out += [
            f"- **System status:** {r['status']} via {r['provider']} {r.get('model', '')}",
            "- **Actual answer:**",
            "",
            "  > " + r["answer"].replace("\n", "\n  > "),
            "",
        ]
        for q in r["citations"]:
            out.append(f'  - cited {q["doc"]}: "{q["quote"][:300]}"')
        det_ok = r["outcome"] in ("correct", "correct_refusal")
        out.append(f"- **Automated verdict (deterministic):** {r['outcome']}")
        fails = (r.get("verification") or {}).get("failures") or []
        if fails:
            out.append(f"- **Verifier dropped claims because:** {', '.join(fails)}")
        if item["id"] in verdicts:
            v = verdicts[item["id"]]
            jud_ok = v["correctness"] in ("correct", "correct_refusal")
            out.append(
                f"- **Judge (provisional):** {v['correctness']}, faithful={v['faithful']}"
                f"; {v.get('reason', '')}"
            )
            if jud_ok != det_ok:
                out.append("- **Disagreement:** judge and deterministic scorer differ - decide.")
        out += [
            "- **Human verdict required:** correct / faithful / citations / refusal "
            "(+ `label_issue` if the expected answer itself looks wrong)",
            "",
        ]
    dest = s.data_path / "review" / f"judge_calibration_{run}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(out), encoding="utf-8")
    print(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
