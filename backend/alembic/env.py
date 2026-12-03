"""Alembic migration environment always using MIGRATOR_DATABASE_URL (pe_migrator)."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import productensure.models  # noqa: F401 - ensures all 27 tables register on Base.metadata
from productensure.core.config import get_settings
from productensure.core.database import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_migrator_url() -> str:
    return get_settings().sync_migrator_database_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    context.configure(
        url=_get_migrator_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using pe_migrator credentials."""
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_migrator_url()
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
