import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# Import all domain model modules so Base.metadata registers every table.
from src.approvals import models as _approvals_models  # noqa: F401
from src.config import settings
from src.database import Base
from src.drugs import models as _drugs_models  # noqa: F401
from src.ingestion import models as _ingestion_models  # noqa: F401
from src.intelligence import models as _intelligence_models  # noqa: F401
from src.security import models as _security_models  # noqa: F401
from src.trials import models as _trials_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

target_metadata = Base.metadata

# SQLite FTS5 virtual tables (and their shadow tables) are managed by hand-written
# migrations; keep autogenerate from trying to drop them.
_FTS_PREFIXES = ("drug_fts", "clinical_trial_fts", "evidence_doc_fts")


def include_object(obj, name, type_, reflected, compare_to):  # noqa: ANN001
    if type_ == "table" and reflected and name and name.startswith(_FTS_PREFIXES):
        return False
    return True


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        include_object=include_object,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode using an async engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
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
