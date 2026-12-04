"""Generate canonical master data + corpus plan deterministically, with output hashes.

Outputs: data/structured/generated/{employees,teams,role_assignments}.csv, demo_personas.json,
generation_manifest.json (git-ignored, reproducible) and data/corpus_plan.csv (committed plan).
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

from pydantic import BaseModel

from shank_assistant.structured.master_data import (
    DATA_DIR,
    build_corpus_plan,
    generate_master,
    load_yaml,
)

OUT = DATA_DIR / "structured" / "generated"


def _write_csv(path: Path, rows: list[BaseModel]) -> None:
    fields = list(type(rows[0]).model_fields)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if v is None else v) for k, v in r.model_dump(mode="json").items()})


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    facts = load_yaml("facts.yaml")
    md = generate_master(facts)
    plan = build_corpus_plan(
        load_yaml("corpus_plan_spec.yaml"),
        load_yaml("authority.yaml"),
        load_yaml("policy_registry.yaml"),
    )
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        OUT / "employees.csv": md.employees,
        OUT / "teams.csv": md.teams,
        OUT / "role_assignments.csv": md.roles,
        DATA_DIR / "corpus_plan.csv": plan,
    }
    for path, rows in files.items():
        _write_csv(path, rows)  # type: ignore[arg-type]
    (OUT / "demo_personas.json").write_text(
        json.dumps(md.personas, indent=2) + "\n", encoding="utf-8"
    )
    manifest = {
        "facts_version": facts["meta"]["version"],
        "seed": facts["meta"]["seed"],
        "python": sys.version.split()[0],
        "sha256": {
            p.relative_to(DATA_DIR).as_posix(): _sha(p)
            for p in [*files, OUT / "demo_personas.json"]
        },
    }
    (OUT / "generation_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"employees={len(md.employees)} teams={len(md.teams)} roles={len(md.roles)} "
        f"personas={len(md.personas)} corpus_plan_items={len(plan)}"
    )
    for k, v in manifest["sha256"].items():
        print(f"  {k}: {v[:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
