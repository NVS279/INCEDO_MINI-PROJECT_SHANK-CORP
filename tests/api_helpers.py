"""Shared helpers for API tests: a TestClient over the ingested fixture corpus with a fake LLM.

The fake LLM is a test double only (runtime never uses canned answers): it behaves like an honest
model that quotes the first line of evidence E1, so verification passes on real retrieved text.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient

from shank_assistant.api.app import ApiServices, create_app
from shank_assistant.api.dev_sessions import DevSessions
from shank_assistant.api.history import ConversationStore
from shank_assistant.auth.data_access import authorized_datasets
from shank_assistant.citations.resolver import CitationResolver
from shank_assistant.generation.answer_service import AnswerService
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult
from shank_assistant.retrieval.dense import DenseRetriever
from shank_assistant.retrieval.hybrid import HybridRetriever
from shank_assistant.retrieval.sparse import SparseIndex
from shank_assistant.sql.sandbox import SqlSandbox
from shank_assistant.sql.service import SqlAnswerService

PERSONAS = ("SCE-0057", "SCE-0411", "SCE-0271", "SCE-0361")
WEB = {"X-Shank-Client": "web"}


class QuoteFirstLineLLM:
    name = "fake"

    def __init__(self) -> None:
        self.last_stats: dict[str, Any] = {}
        self.calls = 0

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.calls += 1
        prompt = "\n".join(m.content for m in request.messages)
        body = prompt.split('<evidence id="E1"', 1)[1].split(">", 1)[1].split("</evidence>")[0]
        line = next(x for x in body.strip().split("\n") if x.strip())
        reply = {
            "answerable": True,
            "claims": [{"text": line, "citations": [{"evidence_id": "E1", "quote": line}]}],
            "refusal_reason": "",
        }
        self.last_stats = {"eval_count": 1}
        return GenerationResult(
            text=json.dumps(reply), provider="fake", model="fake", latency_ms=1.0
        )

    def resident_gb(self) -> float:
        return 0.0

    def unload(self) -> None:
        return None


def make_services(
    ingested: Any, corpus_root: Any, llm: Any | None = None, sql_db: Any | None = None
) -> ApiServices:
    s = ingested.settings
    # Phase 6: production default is real login; these Phase 4/5 suites use the local persona
    # stand-in explicitly (it still refuses any non-loopback bind).
    s = s.model_copy(
        update={"api": s.api.model_copy(update={"dev_personas": PERSONAS, "dev_identities": True})}
    )
    dense = DenseRetriever(ingested.catalog, ingested.embedder, s.qdrant_path, s.retrieval,
                           ingested.audit)  # fmt: skip
    sparse = SparseIndex(ingested.engine) if s.retrieval.strategy != "dense" else None
    retriever = HybridRetriever(dense, sparse, s.retrieval, None, ingested.audit)
    sql = None
    if sql_db is not None:  # Phase 5 structured-data route over the fixture business DB
        sql = SqlAnswerService(SqlSandbox(sql_db, ingested.directory, s.sql), s.sql.display_rows)
    answers = AnswerService(s, ingested.catalog, ingested.directory, retriever,
                            llm or QuoteFirstLineLLM(), ingested.audit, sql=sql)  # fmt: skip
    return ApiServices(
        settings=s,
        catalog=ingested.catalog,
        directory=ingested.directory,
        answers=answers,
        resolver=CitationResolver(ingested.catalog, ingested.ingestor.parse_cache, corpus_root),
        store=ConversationStore(
            ingested.engine,
            ingested.catalog,
            s.api.retention_days,
            data_access=lambda u: set(authorized_datasets(u, ingested.directory)),
        ),
        sessions=DevSessions(s.api.session_ttl_min),
        model_name="fake",
        prompt_name=s.generation.prompt,
        audit=ingested.audit,
        sql=sql,
    )


def client_for(svc: ApiServices, employee_id: str | None = None) -> TestClient:
    c = TestClient(create_app(svc), base_url="http://127.0.0.1:8000")
    if employee_id:
        r = c.post("/api/dev/login", json={"employee_id": employee_id}, headers=WEB)
        assert r.status_code == 200, r.text
    return c


def parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def ask(c: TestClient, cid: str, question: str) -> list[tuple[str, dict[str, Any]]]:
    r = c.post(f"/api/conversations/{cid}/ask", json={"question": question}, headers=WEB)
    assert r.status_code == 200, r.text
    return parse_sse(r.text)


def new_conversation(c: TestClient) -> str:
    r = c.post("/api/conversations", headers=WEB)
    assert r.status_code == 201, r.text
    return str(r.json()["conversation_id"])
