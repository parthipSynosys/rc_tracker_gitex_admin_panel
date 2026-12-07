from sqlalchemy import create_engine, inspect

from app.main import run_migrations


def test_alembic_upgrade_creates_schema(tmp_path):
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    run_migrations(url)
    eng = create_engine(url)
    tables = set(inspect(eng).get_table_names())
    assert {"players", "sessions", "device_commands", "device_state", "settings", "admin_users",
            "audit_log", "alembic_version"} <= tables
    idx = {i["name"] for i in inspect(eng).get_indexes("sessions")}
    assert "uq_sessions_one_active_per_device" in idx
    eng.dispose()
