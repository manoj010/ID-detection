from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_SessionLocal: sessionmaker | None = None


def _ensure_mysql_database(url: str) -> None:
    """Create the MySQL database on first run so a fresh setup needs no manual step."""
    parsed = make_url(url)
    if not parsed.drivername.startswith("mysql") or not parsed.database:
        return
    server = create_engine(parsed.set(database=""), pool_pre_ping=True)
    with server.connect() as conn:
        conn.execute(text(
            f"CREATE DATABASE IF NOT EXISTS `{parsed.database}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        ))
    server.dispose()


def init_engine(url: str | None = None, migrate: bool = True) -> Engine:
    """Connect, and bring the schema to the latest migration (app/migrations)."""
    global _engine, _SessionLocal
    url = url or get_settings().database_url
    if url.startswith("sqlite"):
        _engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    else:
        _ensure_mysql_database(url)
        _engine = create_engine(url, pool_pre_ping=True, pool_recycle=1800)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)

    from app import models  # noqa: F401  register tables

    if migrate:
        from app.migrate import upgrade

        upgrade(_engine)
    return _engine


def _add_missing_columns(engine: Engine) -> None:
    """Only for databases created before migrations existed: add the columns and indexes the
    models have and the tables lack, so the database can be marked as the latest version."""
    from sqlalchemy import inspect
    from sqlalchemy.schema import CreateColumn

    insp = inspect(engine)
    tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in tables:
                table.create(conn)
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have:
                    ddl = CreateColumn(col).compile(dialect=engine.dialect)
                    conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {ddl}"))
            indexes = {i["name"] for i in insp.get_indexes(table.name)}
            for index in table.indexes:
                if index.name not in indexes:
                    index.create(conn)


def session_factory() -> sessionmaker:
    if _SessionLocal is None:
        init_engine()
    return _SessionLocal


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()
