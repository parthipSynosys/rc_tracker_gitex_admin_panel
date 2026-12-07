from sqlalchemy import select

from app.config import Settings
from app.main import create_app, init_database
from app.models import AuditLog, DeviceCommand, Player

from .conftest import DEVICE_KEY, admin_token, play


async def test_device_key_required(client):
    calls = [
        ("GET", "/api/device/commands?device_id=track-1&wait=0", None),
        ("POST", "/api/device/ack", {"device_id": "track-1", "session_id": "x", "accepted": True}),
        ("POST", "/api/device/status", {"device_id": "track-1", "state": "IDLE"}),
        ("POST", "/api/device/results", {"device_id": "track-1", "session_id": "x"}),
    ]
    for headers in ({}, {"X-Device-Key": "wrong"}, {"X-Device-Key": DEVICE_KEY[:-1]}):
        for method, url, body in calls:
            r = await client.request(method, url, json=body, headers=headers)
            assert r.status_code == 401, (method, url, headers, r.text)
    # status without key did not mark the device online
    assert (await client.get("/api/kiosk/state")).json()["device_online"] is False
    ok = await client.get("/api/device/commands?device_id=track-1&wait=0", headers={"X-Device-Key": DEVICE_KEY})
    assert ok.status_code == 204


async def test_empty_device_key_rejects_everything(tmp_path):
    import httpx

    s = Settings(_env_file=None, database_url=f"sqlite:///{(tmp_path / 'k.db').as_posix()}", device_key="",
                 jwt_secret="j" * 40, frontend_dist=str(tmp_path))
    app = create_app(s, create_schema=True)
    init_database(app.state.ctx, create_schema=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/device/status", json={"device_id": "track-1"}, headers={"X-Device-Key": ""})
        assert r.status_code == 401
    app.state.ctx.db.engine.dispose()


async def test_admin_roles(client, device):
    await play(client, device)
    # unauthenticated
    assert (await client.get("/api/admin/overview")).status_code == 401
    assert (await client.get("/api/admin/overview", headers={"Authorization": "Bearer junk"})).status_code == 401
    bad = await client.post("/api/admin/login", json={"email": "admin@test.local", "password": "nope"})
    assert bad.status_code == 401

    admin = await admin_token(client)
    r = await client.post("/api/admin/users", headers=admin,
                          json={"email": "op@test.local", "password": "operator-pass", "role": "operator"})
    assert r.status_code == 201
    op = await admin_token(client, "op@test.local", "operator-pass")

    pid = (await client.get("/api/admin/players", headers=op)).json()["items"][0]["id"]
    # operator: can run the event
    for url in ["/api/admin/overview", "/api/admin/players", f"/api/admin/players/{pid}", "/api/admin/sessions",
                "/api/admin/leaderboard", "/api/admin/settings"]:
        assert (await client.get(url, headers=op)).status_code == 200, url
    assert (await client.post(f"/api/admin/players/{pid}/grant-attempt", headers=op)).status_code == 200
    assert (await client.post("/api/admin/kiosk", json={"open": True}, headers=op)).status_code == 200
    # operator sees masked phones only
    players = (await client.get("/api/admin/players", headers=op)).json()["items"]
    assert players[0]["phone"] == "+971 •• ••• 4567"
    # operator: no settings, delete, export, audit, users
    assert (await client.put("/api/admin/settings", json={"max_attempts": 5}, headers=op)).status_code == 403
    assert (await client.delete(f"/api/admin/players/{pid}", headers=op)).status_code == 403
    assert (await client.get("/api/admin/export/players.csv", headers=op)).status_code == 403
    assert (await client.get("/api/admin/export/sessions.csv", headers=op)).status_code == 403
    assert (await client.get("/api/admin/audit", headers=op)).status_code == 403
    assert (await client.get("/api/admin/users", headers=op)).status_code == 403
    # admin can
    assert (await client.get("/api/admin/players", headers=admin)).json()["items"][0]["phone"] == "+971501234567"
    r = await client.put("/api/admin/settings", json={"max_attempts": 5, "event_name": "Expo"}, headers=admin)
    assert r.status_code == 200 and r.json()["max_attempts"] == 5
    assert (await client.get("/api/kiosk/state")).json()["event_name"] == "Expo"
    assert (await client.get("/api/admin/audit", headers=admin)).status_code == 200


async def test_settings_validation(client):
    admin = await admin_token(client)
    r = await client.put("/api/admin/settings", json={"max_attempts": 0}, headers=admin)
    assert r.status_code == 422
    r = await client.put("/api/admin/settings", json={"default_phone_region": "ZZ"}, headers=admin)
    assert r.status_code == 422


async def test_csv_export_has_category_columns(client, device):
    await play(client, device, total=82)
    admin = await admin_token(client)
    r = await client.get("/api/admin/export/sessions.csv", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    header = r.text.lstrip("﻿").splitlines()[0].split(",")
    for col in ["score_total", "braking_kept", "braking_available", "acceleration_lost", "cornering_detail",
                "time_kept", "count_BRAKE_HARD"]:
        assert col in header, col
    assert header.index("braking_kept") < header.index("acceleration_kept") < header.index("time_kept")
    r = await client.get("/api/admin/export/players.csv", headers=admin)
    assert "+971501234567" in r.text


async def test_delete_player_removes_personal_data(client, device, ctx):
    await play(client, device, total=88)
    admin = await admin_token(client)
    pid = (await client.get("/api/admin/players", headers=admin)).json()["items"][0]["id"]
    r = await client.delete(f"/api/admin/players/{pid}", headers=admin)
    assert r.status_code == 200
    with ctx.db.session() as s:
        p = s.get(Player, pid)
        assert p.phone_e164 is None and p.name == "Deleted player" and p.deleted_at is not None
        for cmd in s.execute(select(DeviceCommand)).scalars():
            assert cmd.payload_json["player_name"] is None
        actions = [a.action for a in s.execute(select(AuditLog)).scalars()]
        assert "player_delete" in actions
        assert "Aisha" not in str([a.details_json for a in s.execute(select(AuditLog)).scalars()])
    assert (await client.get("/api/leaderboard")).json() == []
    # The same phone starts fresh
    r = await client.post("/api/players/check", json={"phone": "0501234567"})
    assert r.json()["attempts_left"] == 3


async def test_spa_and_api_404(client):
    r = await client.get("/api/does-not-exist")
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"
