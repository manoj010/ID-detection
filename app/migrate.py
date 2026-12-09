"""Database migrations (Alembic).

The server upgrades the database on start-up. By hand:

    python -m app.migrate upgrade                     # to the latest version
    python -m app.migrate current                     # which version the database is at
    python -m app.migrate revision "add x to checks"  # new migration from changes in app/models.py
    python -m app.migrate downgrade -1                # one step back
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)
MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def alembic_config(connection=None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def upgrade(engine: Engine) -> None:
    """Bring the database to the latest version.

    A database created before migrations existed (tables, but no alembic_version) is given the
    columns and indexes it lacks and marked as the latest version."""
    from app.db import _add_missing_columns

    tables = set(inspect(engine).get_table_names())
    legacy = "checks" in tables and "alembic_version" not in tables
    if legacy:
        log.info("Database from before migrations: adding missing columns and marking it current")
        _add_missing_columns(engine)
    with engine.begin() as conn:
        cfg = alembic_config(conn)
        if legacy:
            command.stamp(cfg, "head")
        else:
            command.upgrade(cfg, "head")


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from app.db import init_engine

    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "upgrade":
        init_engine()  # upgrades on its own
        return 0
    engine = init_engine(migrate=False)
    with engine.begin() as conn:
        cfg = alembic_config(conn)
        if cmd == "current":
            command.current(cfg, verbose=True)
        elif cmd == "revision":
            command.revision(cfg, message=" ".join(rest) or "change", autogenerate=True)
        elif cmd == "downgrade":
            command.downgrade(cfg, rest[0] if rest else "-1")
        elif cmd == "history":
            command.history(cfg)
        else:
            print(__doc__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
