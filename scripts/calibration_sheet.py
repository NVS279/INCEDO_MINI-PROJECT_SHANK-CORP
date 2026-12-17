"""Human review sheet for the 40-case judge-calibration pack (Phase 7).

Usage: python scripts/calibration_sheet.py RUN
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


def main() -> int:
    run = sys.argv[1]
    s = load_settings()
    pack = yaml.safe_load((PROJECT_ROOT / "data/eval/judge_calibration_p7.yaml").read_text("utf-8"))
    cases = {c.id: c for c in load_golden(PROJECT_ROOT / "data/eval/golden_p5_v1_2.yaml").cases}
    recs = load_checkpoint(s.data_path / "eval_p7" / f"{run}.jsonl")
    verdicts: dict[str, Any] = {}
    for jpath in sorted((PROJECT_ROOT / "docs/experiments/p7").glob(f"{run}__judge_*.json")):
        verdicts.update(json.loads(jpath.read_text("utf-8"))["verdicts"])
    prio = {"multi_hop", "version_conflict", "unanswerable", "acl"}
    out = [
        f"# Judge-calibration review sheet - run `{run}`",
        "",
        "Status: **awaiting human review** (nothing here is human-approved).",
        "",
        HOW,
    ]
    for i, item in enumerate(pack["cases"], start=1):
        c, r = cases[item["id"]], recs.get(item["id"])
        tag = " [priority]" if c.category in prio or i % 4 == 0 else ""
        out += [
            f"## {i}. {c.id} - {c.category}{tag}",
            "",
            f"- **Persona:** {c.persona}  **Expected behaviour:** {c.behavior}",
            f"- **Question:** {c.question}",
        ]
        if c.history:
            out.append(f"- **Earlier turns:** {' / '.join(c.history)}")
        out.append(f"- **Expected values:** {', '.join(c.expect) or '-'}")
        for g in c.gold:
            out.append(f"- **Gold snippet ({g.doc}):** {g.contains[:300]}")
        if r is None:
            out += ["- **System answer:** (not run)", ""]
            continue
        out += [
            f"- **System status:** {r['status']} via {r['provider']} {r.get('model', '')}",
            "- **System answer:**",
            "",
            "  > " + r["answer"].replace("\n", "\n  > "),
            "",
        ]
        for q in r["citations"]:
            out.append(f'  - cited {q["doc"]}: "{q["quote"][:300]}"')
        out.append(f"- **Deterministic score:** {r['outcome']}")
        if item["id"] in verdicts:
            v = verdicts[item["id"]]
            out.append(
                f"- **Judge (provisional):** {v['correctness']}, faithful={v['faithful']}"
                f"; {v.get('reason', '')}"
            )
        out.append("")
    dest = s.data_path / "review" / f"judge_calibration_{run}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(out), encoding="utf-8")
    print(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
