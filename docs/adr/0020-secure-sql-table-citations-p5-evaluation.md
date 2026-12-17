# ADR 0020 — Secure NL→SQL, reusable table citations, 180-item corpus and a frozen held-out set
Status: accepted (Phase 5, 2026-12-17). Spec 01-B (row/field access), 02-C (citations),
03-D (evaluation); V4.1 §5 (selective experiments). Phase plan `docs/phase_plans/05.md`.

## Context
Phase 5 must answer questions over structured business records without widening access, cite
cells/rows as precisely as document passages, grow the corpus to 180 items without duplicate
inflation, and replace the dev-only, assistant-labelled set with a frozen 200-case set whose
held-out splits cannot leak dev evidence. The Phase 3 retrieval baseline must be re-measured on
the larger corpus, and challengers tried only when a measured regression justifies them.

## Decisions and alternatives
1. **NL→SQL = deterministic template parser, not LLM-generated SQL.** `sql/nl2sql.py` maps
   question → `QuerySpec` (dataset, aggregate, measure, group-by, filters) → parameterised SQL.
   Alt: a local LLM writing SQL (needs the model resident beside the reranker, slow on CPU, and
   its SQL is untrusted text that must be validated anyway); hosted LLM (forbidden before the P6
   egress gate). Trade-off: narrower phrasing coverage; unsupported questions say so instead of
   guessing. Compound questions ("How many X …, and what is the policy on Y?") are parsed on the
   data clause only (`data_clause`), the rest is answered from documents (mixed route).
2. **Defence in depth for SQL** (`sql/validator.py`, `sql/sandbox.py`): sqlglot AST allowlist
   (single SELECT, no writes/PRAGMA/ATTACH, join/length limits), execution only over TEMP tables
   materialised with the user's authorized rows and columns, SQLite authorizer, `query_only`,
   timeout and forced LIMIT. Alt: SQL views per role (static, cannot express self/team scopes) or
   row-level filters appended to generated SQL (one bug = full table). The parser is trusted code,
   but the sandbox does not rely on it.
3. **Row/field scope as code** (`auth/data_access.py`): union of named expiring grants, owning
   department head, department head (own department), team manager (managed teams) and self
   service; restricted columns (exception codes, asset cost) need their own grant. Grade or admin
   role never implies data access. A company-wide question from a self/team-scoped user is
   **denied** (partial scope), never answered from the user's own rows (a silently wrong total).
4. **One table-citation view for spreadsheets and SQL** (`citations/table_view.py`,
   `TableCitation.tsx`), with separate contracts: document citations re-check `can_read` on the
   document; SQL citations (`[Dn]`) are owner-scoped, re-execute the stored query under the
   user's *current* scope and flag `stale` when the snapshot or rows changed.
5. **Corpus 180 items as distinct views of canonical tables.** Generated datasets are
   aggregations/slices of `structured/business_data.py`, so documents and SQL agree (tested);
   a 5-gram near-duplicate check (Jaccard > 0.5 or containment ≥ 0.8) rejects derivative
   inflation (0 flagged). Where earlier documents and the new tables disagreed (DOC-038 refresh
   counts, DOC-043 H1 SLA totals) the tables were aligned to the published documents; P1–P4
   documents stay byte-identical.
6. **Frozen 200-case set with evidence families** (`evaluation/golden_p5.py`): dev 120 / test 60
   / confirm 20 over 8 categories; a family (policy versions + derivative views + datasets) belongs
   to exactly one split; the 145 exposed cases are reused in dev only, chosen result-blind by
   sha256(id) with category caps; held-out cases were written before any system run. A lock file
   stores file and per-case hashes; label fixes are recorded as errata (v1.1: 3 labels, none after
   a held-out run). Historical labels (original files) and revalidated labels are scored separately.
   Alt: random split (leaks families), re-labelling silently (destroys comparability).
7. **Retrieval on the expanded corpus: keep the Phase 3 baseline.** Challengers were run only for
   measured triggers (multi-hop crowding, serving p95 > 2 s), one variable each, on dev:
   per-document pool cap 2 (new, targets the diagnosed crowding), bounded adaptive, MiniLM pool 10.
   The cap won on dev multi-hop but lost R@5 on the 145-case regression (answers in the 3rd+ chunk
   of the right document), so it ships **off** (`retrieval.max_chunks_per_doc: 0`, code kept and
   tested). Adaptive: same multi-hop gain, p95 5.1 s. MiniLM: significant MRR/top-1 loss.

## Measured (numbers from code; reports under `var/eval/`, `var/experiments/`, `docs/experiments/`)
- SQL accuracy (`scripts/eval_sql.py`, deterministic): dev 14/21 → 21/21 after three dev-driven
  parser fixes (clause scoping, plurals, order-free multi-word values); held-out test 11/11 and
  confirm 3/3, run once; 0 leaks. Caveat: G5-T030 ("most pending claims") ranked by amount, not
  count, and passed only because the same office leads both (backlog).
- Retrieval, historical labels (145, original labels): Phase 3 reference on 63 items (exp_017)
  R@1 0.750 / R@5 0.958 / MRR 0.893 → same baseline on 180 items (exp_020) 0.625 / 0.917 / 0.809;
  revalidated labels (exp_021) 0.626 / 0.919 / 0.809. In 22 of the 23 rank losses a new Phase 5
  document ranks above the labelled evidence; in the cases inspected it states the same fact (e.g. DOC-140 above DOC-143, DOC-020 above DOC-037);
  historical labels are not widened, so this is reported as a regression, not explained away.
  Multi-hop all-hops@5 on the 11 comparable cases 7/11 → 3/11.
- Primary set, baseline: dev 120 (exp_022 / exp_024 baseline) R@1 0.601 / R@5 0.880 / MRR 0.798,
  multi_hop all-hops 7/16; held-out test+confirm (exp_023, run 2) 0.763 / 0.956 / 0.905 (test
  R@5 0.976, confirm 0.900), multi_hop 11/12, 0 leaks, 1 superseded-version document in a top 5.
- Challengers (exp_024, dev): cap 2 multi_hop 9/16, R@5 −0.006 n.s.; adaptive 9/16, p95 5.1 s;
  MiniLM 10/16 but MRR −0.079 and hit@1 −0.101 (significant). Cap on the 145 regression (exp_025):
  R@5 −0.038 [−0.079, 0.000], 2 W / 6 L → rejected.
- Serving latency (balanced benchmark, `docs/experiments/serving_latency_p5.md`): production
  reranker p50/p95 1.48/2.25 s on the 2,009-chunk index (Phase 3: 1.78 s p95 on 581 chunks) —
  above the 2 s target; MiniLM pool 10 0.58/0.81 s. Owner: P9 (D3-4), with the quality cost above.

## Consequences
- New questions over records need a `VOCAB` entry, not a prompt change; unsupported phrasing is
  refused, which lowers coverage but never fabricates.
- Evaluation numbers on the frozen set are comparable across phases only while the lock matches.
- The test split is reported, never tuned on; confirm is touched once per phase gate.
