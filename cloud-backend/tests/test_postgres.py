"""Runs only when TEST_POSTGRES_URL points at an EMPTY database (CI starts a postgres service).
Checks the real production path: Alembic builds the schema, the app refuses an unmigrated one,
and stats / time series / constraints behave on PostgreSQL."""
import os

import pytest
from fastapi.testclient import TestClient

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL not set")


def test_postgres_end_to_end(monkeypatch):
    from alembic import command
    from sqlalchemy import create_engine
    from app import db as dbm

    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("CLOUD_ADMIN_API_KEY", "a" * 32)
    monkeypatch.setenv("CLOUD_ENROLL_KEY", "e" * 32)
    dbm._engines.clear()
    eng = create_engine(URL)
    # The read-only view depends on audit_events, so it must go before metadata.drop_all().
    with eng.begin() as conn:
        conn.exec_driver_sql("DROP VIEW IF EXISTS audit_events_v")
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    dbm.Base.metadata.drop_all(eng)
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        dbm.init_db()
    dbm._engines.clear()
    command.upgrade(dbm._alembic_config(), "head")

    from app.main import create_app
    A, E = {"X-API-Key": "a" * 32}, {"X-Enroll-Key": "e" * 32}
    with TestClient(create_app()) as c:
        dev = c.post("/api/endpoints/enroll", json={"hostname": "pg-host"}, headers=E).json()
        H = {"X-Endpoint-Token": dev["endpoint_token"]}
        for lat in (10, 30):
            assert c.post("/api/audit", json={"event_type": "mask", "entity_types": {"EMAIL": 1},
                                               "entity_count": 1, "latency_ms": lat}, headers=H).status_code == 201
        st = c.get("/api/audit/stats", headers=A).json()
        assert st["total_events"] == 2 and st["avg_latency_ms"] == 20.0
        pts = c.get("/api/audit/timeseries?hours=3", headers=A).json()["points"]
        assert sum(p["events"] for p in pts) == 2
        assert c.post("/api/policies", json={"entity_type": "PGX", "action": "redact"}, headers=A).status_code == 201
        assert c.post("/api/policies", json={"entity_type": "PGX", "action": "faker"}, headers=A).status_code == 409
    dbm._engines.clear()
    with eng.begin() as conn:
        conn.exec_driver_sql("DROP VIEW IF EXISTS audit_events_v")
    dbm.Base.metadata.drop_all(eng)
    with eng.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")


def test_postgres_concurrent_proposal_decisions(monkeypatch):
    """Simultaneous /approve + /approve and /approve + /reject must allow only one winner."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from alembic import command
    from sqlalchemy import create_engine
    from app import db as dbm

    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("CLOUD_ADMIN_API_KEY", "a" * 32)
    monkeypatch.setenv("CLOUD_ENROLL_KEY", "e" * 32)
    monkeypatch.setenv("CLOUD_COPILOT_ENABLED", "1")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-pg")
    dbm._engines.clear()
    eng = create_engine(URL)
    with eng.begin() as conn:
        conn.exec_driver_sql("DROP VIEW IF EXISTS audit_events_v")
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    dbm.Base.metadata.drop_all(eng)
    dbm._engines.clear()
    command.upgrade(dbm._alembic_config(), "head")

    from app.main import create_app
    A = {"X-API-Key": "a" * 32}
    app = create_app()
    try:
        with TestClient(app) as c:
            # 1. Simultaneous double-approve
            p1 = c.post("/api/copilot/propose",
                        json={"entity_type": "URL", "proposed_action": "redact"}, headers=A).json()["id"]
            bar1 = threading.Barrier(2)

            def do_approve():
                with TestClient(app) as tc:
                    bar1.wait(timeout=10)
                    return tc.post(f"/api/copilot/proposals/{p1}/approve", headers=A).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes1 = sorted([f.result() for f in (pool.submit(do_approve), pool.submit(do_approve))])
            assert codes1 == [200, 409]
            assert c.get("/api/policies/URL", headers=A).json()["action"] == "redact"

            # 2. Simultaneous approve vs reject
            p2 = c.post("/api/copilot/propose",
                        json={"entity_type": "URL", "proposed_action": "faker"}, headers=A).json()["id"]
            bar2 = threading.Barrier(2)

            def call_decision(kind):
                with TestClient(app) as tc:
                    bar2.wait(timeout=10)
                    return tc.post(f"/api/copilot/proposals/{p2}/{kind}", headers=A).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes2 = sorted([f.result() for f in (
                    pool.submit(call_decision, "approve"),
                    pool.submit(call_decision, "reject"),
                )])
            assert codes2 == [200, 409]
    finally:
        dbm._engines.clear()
        with eng.begin() as conn:
            conn.exec_driver_sql("DROP VIEW IF EXISTS audit_events_v")
        dbm.Base.metadata.drop_all(eng)
        with eng.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
