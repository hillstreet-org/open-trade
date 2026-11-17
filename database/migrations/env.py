"""Alembic environment.

The database URL comes from the application settings, not from alembic.ini, so
migrations always target the same database the API uses.
"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "apps" / "api") not in sys.path:
    sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.config import settings  # noqa: E402
from app.db import Base, _resolved_database_url  # noqa: E402
from app import models  # noqa: E402,F401 - register all mappers

# Use the SAME resolved URL the application engine uses. Using the raw
# settings value here would let a relative SQLite path resolve against a
# different working directory, so migrations would create the schema in one
# file while the API read another ("no such table" at runtime).
DATABASE_URL = _resolved_database_url()

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=(
            {"options": f"-csearch_path={settings.db_schema}"}
            if settings.db_schema and not settings.is_sqlite
            else {}
        ),
    )
    with connectable.connect() as connection:
        # InsForge shares one Postgres instance; create the dedicated schema
        # before Alembic writes its version table into it.
        if settings.db_schema and not settings.is_sqlite:
            from sqlalchemy import text as _text

            connection.execute(_text(f'CREATE SCHEMA IF NOT EXISTS "{settings.db_schema}"'))
            connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_as_batch=settings.is_sqlite,
            version_table_schema=settings.db_schema if not settings.is_sqlite else None,
            include_schemas=False,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
