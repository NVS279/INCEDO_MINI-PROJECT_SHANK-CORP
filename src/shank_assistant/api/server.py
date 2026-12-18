"""Production wiring for the local API (one process owns the embedded Qdrant store).

The API process holds a single Qdrant client (`keep_open=True`): embedded Qdrant takes an
exclusive lock, so out-of-process ingestion must not run while the API is up (BACKLOG; P6).
"""

from __future__ import annotations

import logging

from shank_assistant.api.app import ApiServices, Sessions, create_app
from shank_assistant.api.dev_sessions import DevSessions
from shank_assistant.api.governance_routes import AdminOps
from shank_assistant.api.history import ConversationStore
from shank_assistant.app.container import build_answer_service, open_app
from shank_assistant.attachments.service import AttachmentService
from shank_assistant.attachments.store import AttachmentStore
from shank_assistant.auth.credentials import CredentialStore
from shank_assistant.auth.data_access import authorized_datasets
from shank_assistant.auth.login import LoginService
from shank_assistant.auth.sessions import LoginThrottle, SessionStore, ThrottleRule
from shank_assistant.citations.resolver import CitationResolver
from shank_assistant.core.config import PROJECT_ROOT, Settings, load_settings
from shank_assistant.core.resources import ReindexGate
from shank_assistant.indexing.index_build import build_and_activate
from shank_assistant.ingestion.domain_classifier import DomainClassifier
from shank_assistant.ingestion.governance import Governance, load_taxonomy
from shank_assistant.ingestion.ocr_lowconf import refresh as refresh_lowconf
from shank_assistant.ingestion.pipeline import Ingestor
from shank_assistant.observability.metrics import MetricsStore
from shank_assistant.retrieval.dense import DenseRetriever

log = logging.getLogger(__name__)


def _close_dense(obj: object, depth: int = 0) -> None:
    """Close every DenseRetriever reachable through retriever/dense attributes."""
    if isinstance(obj, DenseRetriever):
        obj.close()
        return
    if depth < 4:
        for name in ("retriever", "dense"):
            child = getattr(obj, name, None)
            if child is not None:
                _close_dense(child, depth + 1)


def build_services(settings: Settings | None = None) -> ApiServices:
    app = open_app(settings or load_settings())
    s = app.settings
    answers = build_answer_service(app, keep_alive=s.generation.serve_keep_alive, keep_open=True)
    # The ingestor is used only for its parse cache key (parser + OCR engine identity).
    ing = Ingestor(s, app.catalog, app.audit, app.directory, root=PROJECT_ROOT)
    a = s.auth
    creds = CredentialStore(app.engine, a.password_min_length)
    store = SessionStore(app.engine, a.session_idle_min, a.session_absolute_min)
    window, lock = a.failure_window_min * 60, a.lockout_min * 60
    throttle = LoginThrottle(
        app.engine,
        ThrottleRule(a.max_failures_account, window, lock),
        ThrottleRule(a.max_failures_address, window, lock),
    )
    gen_lock = ReindexGate()
    # P9 observability: API requests are recorded (masked); CLI/eval runs are not
    metrics = MetricsStore(app.engine)
    answers.metrics, answers.channel = metrics, "api"

    def reindex() -> None:
        # The API process owns the embedded Qdrant store: no answer may run while it is swapped.
        with gen_lock:
            _close_dense(answers)  # releases the exclusive store lock; reopened on next query
            build_and_activate(
                app.catalog, app.embedder, s.qdrant_path, contextual=s.embedding.contextual_prefix
            )
            refresh_ocr_conf()

    def refresh_ocr_conf() -> None:
        """P9 gap fix: newly published/replaced scans get low-confidence OCR entries too."""
        if not s.guardrails.ocr_lowconf or s.ingestion.ocr_engine != "tesseract":
            return
        try:
            stats = refresh_lowconf(app.catalog, PROJECT_ROOT,
                                    s.data_path / s.guardrails.ocr_lowconf_file,
                                    s.ingestion.ocr_dpi, lock=answers.lock,
                                    est_ram_gb=s.ingestion.ocr_est_ram_gb)  # fmt: skip
            answers.reload_ocr()
            app.audit.record("system", "ocr_lowconf_refresh", "ok", None, stats)
        except Exception:  # fail safe: normal quote/number/NLI checks still apply
            log.exception("ocr low-confidence refresh failed")
            app.audit.record("system", "ocr_lowconf_refresh", "failed", None, {})

    gov = Governance(
        catalog=app.catalog,
        audit=app.audit,
        directory=app.directory,
        ingestor=Ingestor(s, app.catalog, app.audit, app.directory, root=PROJECT_ROOT),
        reindex=reindex,
        upload_dir=s.data_path / "uploads",
        classifier=DomainClassifier(),
        taxonomy=load_taxonomy(),
        max_bytes=int(s.ingestion.max_file_mb * 1024 * 1024),
        allowed_ext=tuple(s.ingestion.allowed_extensions),
    )
    sessions: Sessions = DevSessions(s.api.session_ttl_min) if s.api.dev_identities else store
    # P10 (ADR 0030): built only when the flag is on; reuses the loaded query embedder.
    atts = (
        AttachmentService(s, AttachmentStore(s.data_path / "attachments.sqlite"), app.embedder,
                          app.audit)
        if s.attachments.enabled
        else None
    )  # fmt: skip
    if atts is not None:
        atts.purge_expired()  # retention: expired attachments never survive a restart
    return ApiServices(
        settings=s,
        catalog=app.catalog,
        directory=app.directory,
        answers=answers,
        resolver=CitationResolver(app.catalog, ing.parse_cache, PROJECT_ROOT),
        store=ConversationStore(
            app.engine,
            app.catalog,
            s.api.retention_days,
            data_access=lambda u: set(authorized_datasets(u, app.directory)),
        ),
        sessions=sessions,
        model_name=s.generation.model,
        prompt_name=s.generation.prompt,
        audit=app.audit,
        sql=getattr(answers, "sql", None),
        login=None
        if s.api.dev_identities
        else LoginService(creds, store, throttle, app.directory, app.audit),
        governance=gov,
        admin=AdminOps(creds, store, app.audit),
        gen_lock=gen_lock,
        metrics=metrics,
        provider_status=getattr(answers.llm, "status", None),
        attachments=atts,
    )


def main() -> None:
    import uvicorn

    svc = build_services()
    api = svc.settings.api
    uvicorn.run(
        create_app(svc), host=api.host, port=api.port, log_level="info", access_log=False
    )  # access log would record conversation IDs


if __name__ == "__main__":
    main()
