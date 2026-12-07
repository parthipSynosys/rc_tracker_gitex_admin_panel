import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app, init_database

from .conftest import ADMIN_EMAIL, ADMIN_PASSWORD, DEVICE_KEY


def test_live_feed_pushes_status_and_admin_feed_needs_token(settings):
    app = create_app(settings, create_schema=True)
    init_database(app.state.ctx, create_schema=True)
    app.state.initialised = True
    h = {"X-Device-Key": DEVICE_KEY}
    with TestClient(app) as c:
        with c.websocket_connect("/ws/live") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello" and hello["state"]["device_online"] is False
            r = c.post("/api/device/status", headers=h, json={"device_id": "track-1", "state": "IDLE"})
            assert r.status_code == 200
            msgs = [ws.receive_json(), ws.receive_json()]
            types = {m["type"] for m in msgs}
            assert types == {"device", "status"}
            status = next(m for m in msgs if m["type"] == "status")
            assert status["online"] is True and "camera_ok" not in status  # admin-only field

        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/admin") as ws:
                ws.receive_json()

        token = c.post("/api/admin/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json()["token"]
        with c.websocket_connect(f"/ws/admin?token={token}") as ws:
            assert ws.receive_json()["type"] == "hello"
            c.post("/api/device/status", headers=h, json={"device_id": "track-1", "state": "IDLE", "camera_ok": True})
            m = ws.receive_json()
            assert m["type"] == "status" and m["camera_ok"] is True
