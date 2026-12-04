"""Validate facts, registry, authority taxonomy, generated master data and corpus plan.

Regenerates in memory (deterministic) and also checks the files on disk match, so a stale or
hand-edited output fails the gate.
"""

from __future__ import annotations

import csv
import sys
from collections import Counter

from shank_assistant.structured.master_data import (
    DATA_DIR,
    build_corpus_plan,
    generate_master,
    load_yaml,
)
from shank_assistant.structured.schemas import CorpusPlanItem
from shank_assistant.structured.validation import (
    validate_corpus_plan,
    validate_facts,
    validate_master,
    validate_registry,
)


def main() -> int:
    facts, authority = load_yaml("facts.yaml"), load_yaml("authority.yaml")
    registry, spec = load_yaml("policy_registry.yaml"), load_yaml("corpus_plan_spec.yaml")
    md = generate_master(facts)
    plan = build_corpus_plan(spec, authority, registry)
    sections = {
        "facts": validate_facts(facts),
        "registry+authority": validate_registry(registry, facts, authority),
        "master data": validate_master(md.employees, md.teams, md.roles, md.personas, facts),
        "corpus plan": validate_corpus_plan(plan, spec, registry, authority),
    }
    plan_file = DATA_DIR / "corpus_plan.csv"
    if plan_file.exists():
        with plan_file.open(encoding="utf-8") as fh:
            on_disk = [
                CorpusPlanItem(
                    **{k: (v or None) if k == "policy_version" else v for k, v in r.items()}
                )
                for r in csv.DictReader(fh)
            ]
        sections["corpus plan file"] = [] if on_disk == plan else ["corpus_plan.csv is stale"]
    else:
        sections["corpus plan file"] = ["corpus_plan.csv missing: run seed"]
    failed = 0
    for name, errs in sections.items():
        print(
            f"[{'PASS' if not errs else 'FAIL'}] {name}"
            + (f" ({len(errs)} errors)" if errs else "")
        )
        for e in errs[:20]:
            print(f"    - {e}")
        failed += len(errs)
    ph = Counter(i.target_phase for i in plan)
    print(
        f"employees={len(md.employees)}; plan phases P1={ph['P1']} P3={ph['P3']} P5={ph['P5']}; "
        f"classes={dict(Counter(i.classification for i in plan))}"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
