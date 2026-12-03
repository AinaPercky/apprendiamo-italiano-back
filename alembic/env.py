# alembic/env.py
import os
import sys
import asyncio
from logging.config import fileConfig
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# AJOUTE TON PROJET AU PYTHONPATH (c’est ÇA qui manquait sous Windows)
sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from alembic import context
import os

# Maintenant l'import marche
from app.models import Base  # ← maintenant ça trouve 'app'
from app.client_applications import client_applications  # register client app table in metadata

# this is the Alembic Config object
config = context.config
from app.database_config import resolve_database_urls

# Keep Alembic on the same database target as the application. In Vercel
# Preview, the resolver refuses to fall back to production DATABASE_URL.
db_url, _, _ = resolve_database_urls(os.environ)
DB_CONNECT_ARGS: dict = {}


def _normalize_db_url(url: str) -> str:
    """Adapte les paramètres Neon/libpq au pilote asyncpg d’Alembic."""
    global DB_CONNECT_ARGS
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if url.startswith("postgresql://") and "+asyncpg" not in url:
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)

    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    ssl_mode = query.pop("sslmode", "")
    query.pop("channel_binding", None)
    DB_CONNECT_ARGS = {"ssl": True} if ssl_mode.lower() in {"require", "verify-ca", "verify-full"} else {}
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))


if db_url:
    config.set_main_option("sqlalchemy.url", _normalize_db_url(db_url))

# Force UTF-8 pour le ini (même si on l’a simplifié)
if config.config_file_name is not None:
    fileConfig(config.config_file_name, encoding="utf-8")

target_metadata = Base.metadata

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=DB_CONNECT_ARGS,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
