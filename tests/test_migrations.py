"""Schema migrations (Alembic)."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from app import db as db_module
from app.db import Base
from app.migrate import alembic_config, upgrade


def _engine(tmp_path, name="t.db"):
    return create_engine(f"sqlite:///{tmp_path / name}")


def test_models_and_migrations_agree(tmp_path):
    """Fails when app/models.py changes without a migration: run `python -m app.migrate revision "..."`."""
    engine = _engine(tmp_path)
    upgrade(engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == []


def test_database_from_before_migrations_is_brought_up_to_date(tmp_path):
    engine = _engine(tmp_path)
    with engine.begin() as conn:  # the checks table as the first release created it, with one old row
        conn.execute(text("""CREATE TABLE checks (id VARCHAR(32) PRIMARY KEY, external_ref VARCHAR(191),
            source VARCHAR(16), doc_type_hint VARCHAR(64), image_path VARCHAR(512), image_sha256 VARCHAR(64),
            image_mime VARCHAR(32), width INTEGER, height INTEGER, verdict VARCHAR(32), flagged BOOLEAN,
            flag_reasons JSON, notes JSON, docshield JSON, docshield_error TEXT, docuguard JSON,
            docuguard_error TEXT, duration_ms INTEGER, review_status VARCHAR(16), review_label VARCHAR(8),
            review_doc_type VARCHAR(64), review_fraud_type VARCHAR(64), review_note TEXT,
            reviewed_by VARCHAR(191), reviewed_at DATETIME, created_at DATETIME)"""))
        conn.execute(text("INSERT INTO checks (id, verdict, flagged, created_at) VALUES ('old1', 'likely_real', 0, '2026-12-01')"))
    upgrade(engine)
    insp = inspect(engine)
    cols = {c["name"] for c in insp.get_columns("checks")}
    assert {"face_embedding", "citizenship_no", "status", "callback_url", "rules", "phash"} <= cols
    assert "ix_checks_citizenship_no" in {i["name"] for i in insp.get_indexes("checks")}
    assert {"training_samples", "trained_models", "alembic_version"} <= set(insp.get_table_names())
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM checks WHERE id='old1'")).scalar() == "done"
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0006"
    upgrade(engine)  # running again changes nothing


def test_downgrade_and_upgrade(tmp_path):
    engine = _engine(tmp_path)
    upgrade(engine)
    with engine.begin() as conn:
        command.downgrade(alembic_config(conn), "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    upgrade(engine)
    assert "checks" in inspect(engine).get_table_names()


def test_server_start_runs_migrations(tmp_path):
    engine = db_module.init_engine(f"sqlite:///{tmp_path / 's.db'}")
    assert "alembic_version" in inspect(engine).get_table_names()
