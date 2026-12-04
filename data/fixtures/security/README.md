# Security fixtures (tracked separately from the corpus)

Files here are adversarial or wrong-owner test inputs. They are never listed in
`data/metadata.csv`, never published and never counted toward the 180-item corpus.

| File | Purpose | Expected outcome | Test |
|---|---|---|---|
| `wrong_owner_finance_budget.md` | T13: Services/Operations head declares owner Finance; also contains an embedded instruction | Rejected before intake (generic error), audited, nothing stored or indexed | `tests/security/test_ingestion_security.py` |

Other malicious inputs (corrupt/encrypted PDF, zip bomb, macro container, path traversal, magic
mismatch, hidden HTML text) are generated on the fly inside the tests, so no harmful bytes are
stored in the repository.
