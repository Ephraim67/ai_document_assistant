import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# Make "app" importable when Alembic runs from the project root
# (alembic/ is a subfolder, so without this, `from app... import` fails).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Import Base AFTER every model file, so every table is registered on
# Base.metadata before autogenerate compares it against the database.
# If a model isn't imported here, autogenerate won't see it and will
# silently skip generating its table.
from app.config import get_settings  # noqa: E402
from app.db import Base  # noqa: E402
from app.models import * # * import all models

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Single source of truth for the DB URL: read it from your app's
# settings (which reads .env), instead of duplicating it in alembic.ini.
config.set_main_option("sqlalchemy.url", get_settings().database_url)

# Model metadata for autogenerate.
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
 
    # NullPool: migrations open one connection, run, and close --
    # no need for a connection pool for a one-shot script.
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    # (config.get_section already picks up the URL we set above via
    # config.set_main_option, since that writes into the same section)
 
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