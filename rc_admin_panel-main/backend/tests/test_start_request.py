"""POST /api/device/start_request: the track's START button while a player is on the result screen."""
import asyncio
from datetime import timedelta

from sqlalchemy import func, select

from app.models import COUNTDOWN, FAILED, DeviceCommand, GameSession

from .conftest import DEVICE_ID, FakeDevice, admin_token, play

URL = "/api/device/start_request"


async def start_request(client, device: FakeDevice, device_id: str = DEVICE_ID, headers=None):
    return await client.post(URL, json={"device_id": device_id}, headers=device.h if headers is None else headers)


async def wait_status(ctx, session_id: str, status: str, timeout: float = 3.0) -> GameSession:
    """The ack is handled in the background (no kiosk request waits for it)."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        with ctx.db.session() as s:
            gs = s.get(GameSession, session_id)
            if gs.status == status or asyncio.get_running_loop().time() > deadline:
                s.expunge(gs)
                return gs
        await asyncio.sleep(0.02)


def count(ctx, model) -> int:
    with ctx.db.session() as s:
        return s.execute(select(func.count()).select_from(model)).scalar_one()


def capture_broadcasts(ctx) -> list[tuple[dict, dict | None]]:
    seen: list[tuple[dict, dict | None]] = []
    real = ctx.hub.broadcast

    def spy(message, admin_message=None):
        seen.append((message, admin_message))
        real(message, admin_message)

    ctx.hub.broadcast = spy
    return seen


async def test_waiting_player_gets_next_attempt(client, device: FakeDevice, ctx):
    first = await play(client, device, total=70)
    events = capture_broadcasts(ctx)

    r = await start_request(client, device)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["queued"] is True and body["session_id"] != first
    sid = body["session_id"]

    # Same reservation as "Play again": attempt 2 of 3, PENDING, start_session command queued
    with ctx.db.session() as s:
        gs = s.get(GameSession, sid)
        assert gs.attempt_no == 2 and gs.status == "PENDING" and gs.device_id == DEVICE_ID
        cmd = s.execute(select(DeviceCommand).where(DeviceCommand.session_id == sid)).scalar_one()
        assert cmd.delivered_at is None and cmd.cancelled_at is None
    assert (await client.get("/api/kiosk/state")).json()["busy"] is True

    # The device picks the command up exactly as the contract specifies and acks it
    polled = await device.poll(wait=1)
    assert polled == {"type": "start_session", "session_id": sid, "player_name": "Aisha K.",
                      "attempt": 2, "max_attempts": 3, "countdown_s": 6}
    assert (await device.ack(sid, True)).status_code == 200
    assert (await wait_status(ctx, sid, COUNTDOWN)).status == COUNTDOWN

    # Usual session events, plus the session the kiosk hands over from (public feed too)
    session_events = [(m, a) for m, a in events if m.get("type") == "session"]
    assert [m["event"] for m, _ in session_events] == ["pending", "countdown"]
    for public, admin in session_events:
        assert public == {"type": "session", "event": public["event"], "session_id": sid, "driver": "Aisha K.",
                          "attempt": 2, "max_attempts": 3, "previous_session_id": first}
        assert admin["previous_session_id"] == first and "name" in admin

    # The game is recorded like any other: attempts_left drops to 1
    await device.status(sid, "RUNNING", clock="0:05", elapsed_s=5.0)
    assert (await device.result(sid, total=88)).status_code == 200
    view = (await client.get(f"/api/sessions/{sid}")).json()
    assert view["attempt"] == 2 and view["attempts_left"] == 1 and view["score_total"] == 88


async def test_no_waiting_player(client, device, ctx):
    r = await start_request(client, device)
    assert r.status_code == 200 and r.json() == {"queued": False, "reason": "no_waiting_player"}
    assert count(ctx, GameSession) == 0 and count(ctx, DeviceCommand) == 0


async def test_result_screen_window_expired(client, device, ctx):
    sid = await play(client, device)
    with ctx.db.session() as s:  # result screen (20 s) + 10 s grace is long over
        gs = s.get(GameSession, sid)
        gs.result_received_at -= timedelta(seconds=31)
        gs.ended_at -= timedelta(seconds=31)
    r = await start_request(client, device)
    assert r.json() == {"queued": False, "reason": "no_waiting_player"}
    assert count(ctx, GameSession) == 1


async def test_repeated_request_creates_no_second_session(client, device, ctx):
    await play(client, device)
    r1 = await start_request(client, device)
    r2 = await start_request(client, device)
    assert r1.json()["queued"] is True
    assert r2.status_code == 200 and r2.json() == {"queued": False, "reason": "busy"}
    assert count(ctx, GameSession) == 2 and count(ctx, DeviceCommand) == 2
    # Still busy once the device has acked and is counting down
    await device.serve_one(wait=1)
    await wait_status(ctx, r1.json()["session_id"], COUNTDOWN)
    await device.status(r1.json()["session_id"], "COUNTDOWN", countdown_left=5)
    assert (await start_request(client, device)).json() == {"queued": False, "reason": "busy"}
    assert count(ctx, GameSession) == 2


async def test_concurrent_requests_one_session(client, device, ctx):
    await play(client, device)
    results = await asyncio.gather(*(start_request(client, device) for _ in range(3)))
    bodies = [r.json() for r in results]
    assert sum(b["queued"] for b in bodies) == 1, bodies
    assert all(b["reason"] == "busy" for b in bodies if not b["queued"])
    assert count(ctx, GameSession) == 2


async def test_attempts_used_up(client, device, ctx):
    for _ in range(3):
        await play(client, device)
    r = await start_request(client, device)
    assert r.status_code == 200 and r.json() == {"queued": False, "reason": "no_attempts_left"}
    assert count(ctx, GameSession) == 3


async def test_wrong_or_missing_key_is_401(client, device, ctx):
    await play(client, device)
    r = await start_request(client, device, headers={"X-Device-Key": "wrong"})
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHORIZED"
    r = await start_request(client, device, headers={})
    assert r.status_code == 401
    assert count(ctx, GameSession) == 1


async def test_kiosk_closed(client, device, ctx):
    await play(client, device)
    h = await admin_token(client)
    assert (await client.post("/api/admin/kiosk", json={"open": False}, headers=h)).status_code == 200
    assert (await start_request(client, device)).json() == {"queued": False, "reason": "kiosk_closed"}


async def test_local_game_running_is_busy(client, device, ctx):
    await play(client, device)
    await device.status(None, "RUNNING", clock="0:10", elapsed_s=10.0)  # local test game, no session
    assert (await start_request(client, device)).json() == {"queued": False, "reason": "busy"}
    assert count(ctx, GameSession) == 1


async def test_rejected_start_uses_no_attempt_and_can_be_retried(client, device, ctx):
    first = await play(client, device)
    events = capture_broadcasts(ctx)
    r = await start_request(client, device)
    sid = r.json()["session_id"]
    await device.serve_one(accept=False, reason="busy", wait=1)
    gs = await wait_status(ctx, sid, FAILED)
    assert gs.status == FAILED and gs.end_reason == "rejected:busy"
    failed = [m for m, _ in events if m.get("type") == "session" and m["event"] == "failed"]
    assert failed and failed[0]["previous_session_id"] == first
    assert (await client.post("/api/players/check", json={"phone": "0501234567"})).json()["attempts_left"] == 2

    # The player is still on the result screen: START again works, still attempt 2
    r = await start_request(client, device)
    assert r.json()["queued"] is True
    with ctx.db.session() as s:
        assert s.get(GameSession, r.json()["session_id"]).attempt_no == 2


async def test_other_players_registration_ends_the_handover(client, device, ctx):
    await play(client, device)
    # A new player registered on the kiosk but the track rejected it: the kiosk has moved on.
    serve = asyncio.create_task(device.serve_one(accept=False, reason="busy"))
    r = await client.post("/api/sessions", json={"name": "Omar Saleh", "phone": "0559876543", "consent": True})
    await serve
    assert r.status_code == 503
    assert (await start_request(client, device)).json() == {"queued": False, "reason": "no_waiting_player"}
