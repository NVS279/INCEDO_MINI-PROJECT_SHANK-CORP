# Learning notes

## Phase 0 — foundations
**Local-first.** Like a calculator app vs. a website: everything runs on the laptop, so it works
offline, costs nothing and private data never leaves. Price: slower answers on a CPU.

**Classification vs ACL.** ACL answers *who may read* a document; classification answers *where the
data may travel*. A CFO may read payroll (ACL), but payroll still must never go to a cloud model
(classification = restricted).

**Deny by default.** If a label is missing or unknown, treat it as the most secret thing
(`Classification.UNKNOWN` is the highest level). Bugs then fail safe instead of leaking.

**Why the classifier cannot grant upload authority.** The uploader controls the file's text, so the
classifier's opinion can be steered. Authority comes from the server's record of who you are and
what you were granted. The classifier only catches mistakes ("you said Operations but this reads like Finance").

**One heavy model at a time.** Two 4 GB models on a machine with 5 GB free → Windows pages to disk
and everything crawls. The admission lock makes the second job wait or degrade instead.

**Deterministic data.** Same seed → same 500 employees. That makes tests, evaluation labels and
bug reports reproducible.

### Quiz
1. A Finance manager can read a confidential budget. May it be sent to Gemini after Phase 6? Why?
2. Why does `strongest([])` return UNKNOWN instead of PUBLIC?
3. What stops a future developer's new HTTP call from bypassing the egress policy?
