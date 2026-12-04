"""Alembic environment: resolves the DB from Settings unless a URL is passed explicitly."""

from __future__ import annotations

from alembic import context

from shank_assistant.core.config import load_settings
from shank_assistant.core.db import make_engine

config = context.config
url = config.get_main_option("sqlalchemy.url")

if url:
    from pathlib import Path

    engine = make_engine(Path(url.removeprefix("sqlite:///")))
else:
    engine = make_engine(load_settings().sqlite_path)

try:
    with engine.connect() as connection:
        context.configure(connection=connection, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()  # release the file handle (Windows cannot delete open SQLite files)
