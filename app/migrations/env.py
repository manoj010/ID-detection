"""Alembic environment. The connection comes from app.db (config.attributes["connection"]) or DATABASE_URL."""

from alembic import context
from sqlalchemy import create_engine

from app import models  # noqa: F401  register tables
from app.config import get_settings
from app.db import Base

config = context.config
target_metadata = Base.metadata


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata,
                      render_as_batch=connection.dialect.name == "sqlite", compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as conn:
        _run(conn)
        conn.commit()
