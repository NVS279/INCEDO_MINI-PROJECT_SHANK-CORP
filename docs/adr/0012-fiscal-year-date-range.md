# ADR 0012 — Fiscal-year questions are a date range, not a single as-of date
Status: accepted (Phase 2; fixes a Phase 1 limitation)

## Context
Phase 1 mapped "FY2026-27" to 1 April 2026 and kept only the version in force that day. A policy
that changed mid-year (WFH v2 from 2026-07-01, DOC-134 superseding DOC-135) was then answered with
only the old value — a version error that looks authoritative.

## Decision
`parse_temporal` returns `TemporalScope(range_start=1 Apr Y, as_of=31 Mar Y+1)` for a validated
FY label (end year must be start + 1, otherwise no fiscal year is assumed). The vector filter keeps
versions whose effective window overlaps the range (`eff_from <= as_of AND eff_to >= range_start`);
`select_versions` keeps every such version so the answer can state both values with their dates.
`scope.label()` shows the range to the user and the model. Parent expansion re-checks the same rule.

## Consequences / tests
Point-in-time questions are unchanged. Future versions (effective after the range) stay excluded.
Tests: `tests/unit/test_as_of_and_versions.py::test_fiscal_year_is_a_range`,
`tests/security/test_parent_expansion.py`, dev case P2-013.
