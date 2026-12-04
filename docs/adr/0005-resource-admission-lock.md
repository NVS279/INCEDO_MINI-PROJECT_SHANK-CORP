# ADR 0005 — Heavy-model admission lock and RAM reserve
Status: accepted (mechanism Phase 0; reserve value provisional until measured)

## Context
16 GB laptop; measured available RAM 4.37 GB and 6.15 GB at two moments on 2026-12-04 with normal
apps open. Loading an 8B Q4 model (~4.3 GB weights on disk for local `llama3`) alongside a reranker
would push Windows into paging.

## Alternatives
1. **Single cross-thread + cross-process lock with RAM admission check (selected):** simple, provable.
2. Adaptive multi-tier scheduler — spec says avoid unless measurements justify.
3. No lock, rely on Ollama's own limits — does not cover rerankers/NLI/Whisper in our process.

## Decision
`HeavyModelLock.admit(model, est_ram_gb)`: threading lock + OS file lock (msvcrt/fcntl) + require
`available ≥ estimate + min_free_ram_gb` (2.0 GB provisional; 1.5 GB in `low_memory` profile).
Refusal raises `ResourceUnavailable` (→ queue/degrade, never skip security).

## Evidence
Tests: no thread overlap (peak concurrency 1 of 6 threads); a second OS process is refused while
held and succeeds after release; admission denied when RAM is insufficient (injected reading).

## Evidence update (2026-12-04, real run)
qwen2.5:3b-instruct admitted (est. 2.8 GB) and peaked at 2.02 GB Ollama-tree RSS; system available
never fell below 4.58 GB. llama3 8B refused **before loading** ("need 7.30 GB, have 6.66 GB") —
the lock worked as designed. Note: Ollama runs models in a child `llama-server.exe`; RAM sampling
must cover the process tree.

## Evidence update (Phase 1, exp_001 full run)
With the answer model kept warm (`keep_alive 10m`) the lock refused 24 consecutive questions:
it required `2.1 + 2.0 GB` free although the 2.76 GB model was already resident (available had
fallen to 3.82 GB, partly because a type-check ran concurrently). Fix: `admit(..., resident_gb)`
— `OllamaClient.resident_gb()` reads `/api/ps`, and admission needs only
`max(0, estimate − resident) + reserve`. Unit test
`test_already_resident_model_needs_only_the_reserve`.
Second finding (re-run): `/api/ps` reports 2.02 GB for the warm model, but the runner's measured
RSS grows to ~3.5 GB on 2.4k-token prompts, so 10 more cases were refused while 3.56 GB was free.
`resident_gb()` now returns max(reported size, measured Ollama process-tree RSS) for a loopback
Ollama (`core.resources.ollama_tree_rss_gb`), and `generation.est_ram_gb` is 3.6 (measured peak
3.53 GB). Cold start therefore needs 5.6 GB free; a warm model needs only the 2.0 GB reserve.

## How to change
Tune the reserve from Phase 1 measurements; Ollama env (`OLLAMA_MAX_LOADED_MODELS=1`,
`OLLAMA_NUM_PARALLEL=1`) to be verified against current Ollama docs before use (Phase 0 fetch failed).
