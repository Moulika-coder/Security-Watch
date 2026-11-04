from logging.config import fileConfig

from alembic import context
from fg_api import models  # noqa: F401  (registers tables on Base.metadata)
from fg_api.core.db import Base, get_engine

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations() -> None:
    with get_engine().connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # SQLite-friendly ALTER TABLE
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
