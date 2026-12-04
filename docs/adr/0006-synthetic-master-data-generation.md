# ADR 0006 — Deterministic synthetic master data and corpus plan
Status: accepted (Phase 0)

## Context
Need 500 consistent employees, policies with versions, and a 180-item plan whose counts hold on
three axes (owner/source/format) without hand-maintained duplicates.

## Alternatives
1. **Facts YAML (rules) + seeded Python generator (records) + validators (selected).**
2. Faker-based generation — output can change across Faker versions; adds a dependency.
3. LLM-written records — non-deterministic, numbers drift, costs tokens.

## Decision
`facts.yaml` = single source of business rules (versioned values with effective dates);
generator `structured/master_data.py` with `random.Random(seed)` + built-in name pools; outputs
hashed in `generation_manifest.json`. Corpus plan built from explicit matrices
(`corpus_plan_spec.yaml`) using even interleaving; policy versions reserve slots first; public
slots only for `public_ok` doc types. Validators check every marginal, FK, cycle, band and trap.

## Consequences
Determinism verified in-process (tests). Cross-Python-version determinism is not guaranteed by
`random`; hashes record the Python version used. Generated tables are git-ignored (regenerate with
`tasks.py seed`); `corpus_plan.csv` is committed as the plan.
