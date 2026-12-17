# API (Phase 4, local only — `http://127.0.0.1:8000`)
OpenAPI JSON: `GET /api/openapi.json` (interactive docs disabled). Contracts: `src/shank_assistant/api/schemas.py`.
All `/api` responses: `Cache-Control: no-store`, CSP, `nosniff`, `X-Frame-Options: DENY`.
Writes (POST/DELETE) require header `X-Shank-Client: web` and a same/allowed origin (else 403).
Identity: dev persona cookie `shank_dev_session` (httpOnly, SameSite=Strict, path `/api`) — **local
development only, not authentication** (Phase 6 replaces it). No session → 401.

| Method | Path | Access | Result / errors |
|---|---|---|---|
| GET | `/api/health` | public | `{status, index_ready, generator}` — no config details |
| GET | `/api/dev/personas` | public (dev only) | allow-listed synthetic personas; 404 when `api.dev_identities=false` |
| POST | `/api/dev/login` `{employee_id}` | loopback, dev only | `Me` + cookie; 403 persona not offered/inactive |
| POST | `/api/dev/logout` | — | 204, token revoked |
| GET | `/api/me` | session | `Me` (roles, `auth_mode: dev_persona`) |
| GET/POST | `/api/conversations` | session | own conversations only / create (201; 409 at limit) |
| GET/DELETE | `/api/conversations/{id}` | owner | messages re-authorized on read; others' IDs → 404 |
| POST | `/api/conversations/{id}/ask` `{question ≤1000}` | owner | `text/event-stream`: `accepted` (user turn) → `progress {stage}`* → one `answer {message}` or `error`; 422 invalid, 503 busy |
| GET | `/api/messages/{mid}/citations/{n}` | owner + `can_read` | `SourceOut` (quote, version, effective, owner, classification, location, `precision` exact/approximate, page boxes or text context); 404 otherwise |
| GET | `/api/documents/{doc_id}/pages/{p}.png` | `can_read` | page image; 404 for forbidden, missing, non-PDF or out-of-range |

Stages: `queued, understanding, retrieving, generating, verifying` (names only, never content).
Answer `status`: `answered, partial, refused, unavailable, clarify, info`; history may show
`withdrawn` (a cited source is no longer readable — the whole answer is hidden).
Example: `curl -N -X POST -H "X-Shank-Client: web" -H "Content-Type: application/json" -b cookies.txt -d '{"question":"What is the L3 domestic per diem?"}' http://127.0.0.1:8000/api/conversations/<id>/ask`
### Phase 5: data answers and table citations
| GET | `/api/messages/{mid}/sql-citations/{n}` | owner + current data scope | `SourceOut` with `viewer: "table"` and `table` (`TableView`: columns, rows of cells, `cited` flags, truncated) + `SqlCitationOut` (dataset(s), verified query template + parameters, snapshot `BIZ-<hash>`, scope basis, row count, `stale`); the query is **re-executed under the caller's current scope**; 404 for missing/forbidden alike |
|---|---|---|---|
Data answers cite `[Dn]` (SQL) beside `[n]` (documents); stage `querying data` precedes the answer. Spreadsheet citations (`/citations/{n}`) also return `viewer: "table"` with highlighted cited cells, sheet/row/column and source version. A denied data question returns no numbers and falls back to documents.


## Phase 6 additions (real sign-in; dev routes return 404 unless `api.dev_identities`)
| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/api/auth/mode` | anyone | `session` or `dev_persona` |
| POST | `/api/auth/login` | anyone | `{employee_id, password}` → httpOnly cookie `shank_session`; 401 generic, 429 locked |
| POST | `/api/auth/logout`, `/api/auth/logout-all` | signed in | revoke this / all sessions |
| POST | `/api/documents` (multipart) | L3–L5 of the owner dept | `title, owner, doc_type, access, file[, supersedes, effective_from]` → `pending_review` / `quarantined` |
| GET | `/api/documents/mine`, `/api/review/queue` | signed in | own uploads; items this user may review (cross-department items carry no text) |
| POST | `/api/review/{id}/approve` `{scope}` · `/reject` `{reason}` · `/cross` `{decision: release|block}` | eligible reviewer | never the uploader; admins refused |
| POST | `/api/documents/{id}/retire` · `/revoke` `{principal}` | owner head / delegate | immediate; index rebuilt |
| POST | `/api/admin/users/{emp}/revoke-sessions` · `/disable` | `system_admin` | no content access |
| GET | `/api/admin/audit?action=` | `security_auditor` | metadata only |
