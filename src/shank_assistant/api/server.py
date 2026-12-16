"""Production wiring for the local API (one process owns the embedded Qdrant store).

The API process holds a single Qdrant client (`keep_open=True`): embedded Qdrant takes an
exclusive lock, so out-of-process ingestion must not run while the API is up (BACKLOG; P6).
"""

from __future__ import annotations

from shank_assistant.api.app import ApiServices, create_app
from shank_assistant.api.dev_sessions import DevSessions
from shank_assistant.api.history import ConversationStore
from shank_assistant.app.container import build_answer_service, open_app
from shank_assistant.auth.data_access import authorized_datasets
from shank_assistant.citations.resolver import CitationResolver
from shank_assistant.core.config import PROJECT_ROOT, Settings, load_settings
from shank_assistant.ingestion.pipeline import Ingestor


def build_services(settings: Settings | None = None) -> ApiServices:
    app = open_app(settings or load_settings())
    s = app.settings
    answers = build_answer_service(app, keep_open=True)
    # The ingestor is used only for its parse cache key (parser + OCR engine identity).
    ing = Ingestor(s, app.catalog, app.audit, app.directory, root=PROJECT_ROOT)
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
        sessions=DevSessions(s.api.session_ttl_min),
        model_name=s.generation.model,
        prompt_name=s.generation.prompt,
        audit=app.audit,
        sql=getattr(answers, "sql", None),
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
