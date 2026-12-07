from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
import pytest_asyncio

from app.config import Settings
from app.main import create_app, init_database

DEVICE_KEY = "test-device-key-0123456789"
DEVICE_ID = "track-1"
ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "admin-pass-123"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        device_key=DEVICE_KEY,
        jwt_secret="test-jwt-secret-" + "x" * 32,
        admin_email=ADMIN_EMAIL,
        admin_password=ADMIN_PASSWORD,
        ack_timeout_s=3.0,
        rate_limit_check_per_min=0,
        rate_limit_sessions_per_min=0,
        frontend_dist=str(tmp_path / "no-dist"),
        abandon_grace_s=0.3,
        log_level="WARNING",
    )


@pytest_asyncio.fixture
async def app(settings):
    application = create_app(settings, create_schema=True)
    init_database(application.state.ctx, create_schema=True)
    yield application
    application.state.ctx.db.engine.dispose()


@pytest_asyncio.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def ctx(app):
    return app.state.ctx


class FakeDevice:
    """Speaks the device contract against the in-process app."""

    def __init__(self, client: httpx.AsyncClient, device_id: str = DEVICE_ID, key: str = DEVICE_KEY):
        self.c = client
        self.device_id = device_id
        self.h = {"X-Device-Key": key}
        self.commands: list[dict[str, Any]] = []

    async def status(self, session_id: str | None = None, state: str = "IDLE", **kw) -> httpx.Response:
        body = {
            "device_id": self.device_id, "session_id": session_id, "state": state,
            "countdown_left": kw.pop("countdown_left", None), "clock": kw.pop("clock", "0:00"),
            "elapsed_s": kw.pop("elapsed_s", 0.0), "live_score": kw.pop("live_score", None),
            "events": kw.pop("events", {"BRAKE": 0, "ACCEL": 0, "CORNER": 0}),
            "sensor_connected": kw.pop("sensor_connected", True), "camera_ok": True,
            "sent_at": datetime.now().astimezone().isoformat(), **kw,
        }
        return await self.c.post("/api/device/status", json=body, headers=self.h)

    async def poll(self, wait: float = 3) -> dict[str, Any] | None:
        r = await self.c.get(f"/api/device/commands?device_id={self.device_id}&wait={wait}", headers=self.h)
        if r.status_code == 204:
            return None
        assert r.status_code == 200, r.text
        cmd = r.json()["command"]
        self.commands.append(cmd)
        return cmd

    async def ack(self, session_id: str, accepted: bool = True, reason: str | None = None) -> httpx.Response:
        body: dict[str, Any] = {"device_id": self.device_id, "session_id": session_id, "accepted": accepted}
        if reason:
            body["reason"] = reason
        return await self.c.post("/api/device/ack", json=body, headers=self.h)

    async def serve_one(self, accept: bool = True, reason: str | None = None, wait: float = 3) -> dict | None:
        cmd = await self.poll(wait)
        if cmd is not None:
            await self.ack(cmd["session_id"], accept, None if accept else (reason or "busy"))
        return cmd

    def result_body(self, session_id: str, total: float | None = 82, elapsed: float = 30.0,
                    ended_at: datetime | None = None, **kw) -> dict[str, Any]:
        ended = ended_at or datetime.now(timezone.utc)
        cats = [
            {"key": "braking", "name": "Braking", "kept": 23, "available": 35, "lost": 12, "detail": "1 hard"},
            {"key": "acceleration", "name": "Acceleration", "kept": 25, "available": 25, "lost": 0, "detail": "clean"},
            {"key": "cornering", "name": "Cornering", "kept": 20, "available": 25, "lost": 5, "detail": "1 medium"},
            {"key": "time", "name": "Time", "kept": 14, "available": 15, "lost": 1, "detail": f"{elapsed} s"},
        ]
        body = {
            "device_id": self.device_id, "session_id": session_id, "game_number": 1,
            "started_at": (ended - timedelta(seconds=elapsed)).isoformat(), "ended_at": ended.isoformat(),
            "end_reason": "finish", "elapsed_s": elapsed, "overtime_s": 0.0, "clock": "0:30",
            "sensor_connected": total is not None,
            "score": {"total": total, "available": 100, "categories": cats},
            "counts": {"BRAKE": {"NORMAL": 0, "MEDIUM": 0, "HARD": 1}, "ACCEL": {"NORMAL": 1, "MEDIUM": 0, "HARD": 0},
                       "CORNER": {"MEDIUM": 1, "HARD": 0}},
            "events": [{"time": "14:03:21.4", "type": "BRAKE", "level": "HARD", "peak_cms2": 120.0,
                        "duration_s": 0.8, "direction": None, "turn_deg": None}],
            "distance_cm": 312.5,
        }
        body.update(kw)
        return body

    async def result(self, session_id: str, **kw) -> httpx.Response:
        return await self.c.post("/api/device/results", json=self.result_body(session_id, **kw), headers=self.h)


@pytest_asyncio.fixture
async def device(client) -> FakeDevice:
    d = FakeDevice(client)
    r = await d.status()
    assert r.status_code == 200
    return d


async def start_session(client, device: FakeDevice, name="Aisha Khan", phone="050 123 4567",
                        accept=True, reason=None) -> httpx.Response:
    """Submit from the kiosk while the fake device serves the command."""
    serve = asyncio.create_task(device.serve_one(accept=accept, reason=reason))
    r = await client.post("/api/sessions", json={"name": name, "phone": phone, "consent": True})
    await serve
    return r


async def play(client, device: FakeDevice, name="Aisha Khan", phone="050 123 4567", **result_kw) -> str:
    r = await start_session(client, device, name, phone)
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    await device.status(sid, "RUNNING", clock="0:05", elapsed_s=5.0, live_score=90)
    rr = await device.result(sid, **result_kw)
    assert rr.status_code == 200, rr.text
    await device.status()  # back to IDLE
    return sid


async def admin_token(client, email=ADMIN_EMAIL, password=ADMIN_PASSWORD) -> dict[str, str]:
    r = await client.post("/api/admin/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
