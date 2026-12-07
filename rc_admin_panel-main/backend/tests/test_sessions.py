import asyncio

from sqlalchemy import func, select

from app.models import FAILED, FINISHED, DeviceCommand, GameSession

from .conftest import FakeDevice, admin_token, play, start_session


async def check(client, phone="050 123 4567"):
    r = await client.post("/api/players/check", json={"phone": phone})
    assert r.status_code == 200, r.text
    return r.json()


async def test_full_flow_and_contract_command(client, device: FakeDevice, ctx):
    r = await start_session(client, device)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["attempt"] == 1 and body["max_attempts"] == 3 and body["attempts_left_after"] == 2
    assert body["countdown_s"] == 6
    # Command exactly as the contract specifies
    cmd = device.commands[0]
    assert cmd == {"type": "start_session", "session_id": body["session_id"], "player_name": "Aisha K.",
                   "attempt": 1, "max_attempts": 3, "countdown_s": 6}

    state = (await client.get("/api/kiosk/state")).json()
    assert state["busy"] is True and state["current"]["driver"] == "Aisha K."

    await device.status(body["session_id"], "COUNTDOWN", countdown_left=3)
    await device.status(body["session_id"], "RUNNING", clock="0:21", elapsed_s=21.0, live_score=85)
    with ctx.db.session() as s:
        assert s.get(GameSession, body["session_id"]).status == "RUNNING"

    rr = await device.result(body["session_id"], total=82, elapsed=30.5)
    assert rr.status_code == 200 and rr.json()["duplicate"] is False
    await device.status()

    view = (await client.get(f"/api/sessions/{body['session_id']}")).json()
    assert view["status"] == FINISHED and view["score_total"] == 82 and view["rank"] == 1
    assert view["attempts_left"] == 2 and len(view["categories"]) == 4
    assert "phone" not in str(view).lower()
    state = (await client.get("/api/kiosk/state")).json()
    assert state["busy"] is False and state["current"] is None


async def test_three_attempt_limit_and_every_score_stored(client, device, ctx):
    scores = [70, 90, 40]
    for total in scores:
        await play(client, device, total=total)
    assert await check(client) == {"attempts_left": 0, "max_attempts": 3}
    r = await client.post("/api/sessions", json={"name": "Aisha Khan", "phone": "+971501234567", "consent": True})
    assert r.status_code == 403 and r.json()["code"] == "NO_ATTEMPTS_LEFT"
    with ctx.db.session() as s:
        stored = s.execute(select(GameSession.score_total).order_by(GameSession.attempt_no)).scalars().all()
    assert stored == scores  # every attempt stored exactly as sent, including the lower ones
    lb = (await client.get("/api/leaderboard")).json()
    assert lb[0]["best_score"] == 90


async def test_check_never_returns_name(client, device):
    await play(client, device)
    data = await check(client, "971501234567")
    assert set(data) == {"attempts_left", "max_attempts"}
    assert data["attempts_left"] == 2


async def test_extra_attempt_granted_by_admin(client, device, ctx):
    for _ in range(3):
        await play(client, device)
    h = await admin_token(client)
    pid = (await client.get("/api/admin/players", headers=h)).json()["items"][0]["id"]
    r = await client.post(f"/api/admin/players/{pid}/grant-attempt", headers=h)
    assert r.status_code == 200 and r.json()["attempts_left"] == 1
    assert await check(client) == {"attempts_left": 1, "max_attempts": 4}
    r = await start_session(client, device)
    assert r.status_code == 201 and r.json()["attempt"] == 4 and r.json()["attempts_left_after"] == 0


async def test_concurrent_submits_one_201_one_409(client, device, ctx):
    serve = asyncio.create_task(device.serve_one())
    r1, r2 = await asyncio.gather(
        client.post("/api/sessions", json={"name": "Aisha Khan", "phone": "0501234567", "consent": True}),
        client.post("/api/sessions", json={"name": "Omar Saleh", "phone": "0559876543", "consent": True}),
    )
    await serve
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], (r1.text, r2.text)
    busy = r1 if r1.status_code == 409 else r2
    assert busy.json()["code"] == "TRACK_BUSY"
    with ctx.db.session() as s:
        assert s.execute(select(func.count()).select_from(GameSession)).scalar_one() == 1
        assert s.execute(select(func.count()).select_from(DeviceCommand)).scalar_one() == 1


async def test_concurrent_submits_same_phone(client, device, ctx):
    serve = asyncio.create_task(device.serve_one())
    payload = {"name": "Aisha Khan", "phone": "0501234567", "consent": True}
    r1, r2 = await asyncio.gather(client.post("/api/sessions", json=payload), client.post("/api/sessions", json=payload))
    await serve
    assert sorted([r1.status_code, r2.status_code]) == [201, 409]
    assert (await check(client))["attempts_left"] == 2


async def test_second_submit_while_running_gets_track_busy(client, device):
    r = await start_session(client, device)
    sid = r.json()["session_id"]
    await device.status(sid, "RUNNING", clock="0:03")
    r2 = await client.post("/api/sessions", json={"name": "Omar Saleh", "phone": "0559876543", "consent": True})
    assert r2.status_code == 409 and r2.json()["code"] == "TRACK_BUSY"


async def test_ack_timeout_is_503_and_attempt_not_used(client, device, ctx):
    ctx.config.ack_timeout_s = 0.4
    r = await client.post("/api/sessions", json={"name": "Aisha Khan", "phone": "0501234567", "consent": True})
    assert r.status_code == 503 and r.json()["code"] == "DEVICE_OFFLINE"
    assert await check(client) == {"attempts_left": 3, "max_attempts": 3}
    with ctx.db.session() as s:
        gs = s.execute(select(GameSession)).scalar_one()
        assert gs.status == FAILED and gs.end_reason == "ack_timeout"
    # The undelivered command is cancelled: a late poll gets nothing
    assert await device.poll(wait=0) is None
    # A late ack is ignored (409, logged), never 500
    late = await device.ack(gs.id, True)
    assert late.status_code == 409
    # Track is free again
    ctx.config.ack_timeout_s = 3.0
    r = await start_session(client, device)
    assert r.status_code == 201 and r.json()["attempt"] == 1


async def test_device_rejects_busy_attempt_not_used(client, device, ctx):
    r = await start_session(client, device, accept=False, reason="busy")
    assert r.status_code == 503 and r.json()["code"] == "DEVICE_REJECTED"
    assert await check(client) == {"attempts_left": 3, "max_attempts": 3}
    with ctx.db.session() as s:
        assert s.execute(select(GameSession.end_reason)).scalar_one() == "rejected:busy"


async def test_duplicate_result_not_double_stored(client, device, ctx):
    r = await start_session(client, device)
    sid = r.json()["session_id"]
    first = await device.result(sid, total=77)
    second = await device.result(sid, total=99)  # retry from the device outbox (even if different)
    assert first.status_code == 200 and first.json()["duplicate"] is False
    assert second.status_code == 200 and second.json() == {"ok": True, "duplicate": True}
    with ctx.db.session() as s:
        rows = s.execute(select(GameSession)).scalars().all()
        assert len(rows) == 1 and rows[0].score_total == 77
    assert (await check(client))["attempts_left"] == 2


async def test_result_stored_verbatim_with_null_total(client, device, ctx):
    r = await start_session(client, device)
    sid = r.json()["session_id"]
    body = device.result_body(sid, total=None, extra_field_from_future_firmware={"x": 1})
    rr = await client.post("/api/device/results", json=body, headers=device.h)
    assert rr.status_code == 200
    with ctx.db.session() as s:
        gs = s.get(GameSession, sid)
        assert gs.result_json == body and gs.score_total is None and gs.status == FINISHED
    assert (await client.get("/api/leaderboard")).json() == []


async def test_unknown_session_ids_never_500(client, device):
    r = await device.status("00000000-0000-0000-0000-000000000000", "RUNNING")
    assert r.status_code == 200
    r = await device.result("00000000-0000-0000-0000-000000000000")
    assert r.status_code == 200 and r.json()["ignored"] is True
    r = await device.ack("00000000-0000-0000-0000-000000000000", True)
    assert r.status_code == 409


async def test_kiosk_closed_and_device_offline(client, ctx):
    r = await client.post("/api/sessions", json={"name": "Aisha Khan", "phone": "0501234567", "consent": True})
    assert r.status_code == 503 and r.json()["code"] == "DEVICE_OFFLINE"
    h = await admin_token(client)
    assert (await client.post("/api/admin/kiosk", json={"open": False}, headers=h)).status_code == 200
    r = await client.post("/api/sessions", json={"name": "Aisha Khan", "phone": "0501234567", "consent": True})
    assert r.status_code == 423 and r.json()["code"] == "KIOSK_CLOSED"
    assert (await client.get("/api/kiosk/state")).json()["kiosk_open"] is False


async def test_validation_codes(client, device):
    cases = [
        ({"name": "   ", "phone": "0501234567", "consent": True}, "INVALID_NAME"),
        ({"name": "Aisha", "phone": "12", "consent": True}, "INVALID_PHONE"),
        ({"name": "Aisha", "phone": "0501234567", "consent": False}, "CONSENT_REQUIRED"),
        ({"name": "Aisha", "phone": "0501234567"}, "CONSENT_REQUIRED"),
        ({"name": "Aisha", "phone": "0501234567", "consent": "yes please"}, "CONSENT_REQUIRED"),
    ]
    for payload, code in cases:
        r = await client.post("/api/sessions", json=payload)
        assert r.status_code == 422 and r.json()["code"] == code, (payload, r.text)
    r = await client.post("/api/players/check", json={"phone": "abc"})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_PHONE"


async def test_abandoned_session_closes_without_score(client, device, ctx):
    ctx.config.abandon_grace_s = 0.0
    r = await start_session(client, device)
    sid = r.json()["session_id"]
    with ctx.db.session() as s:  # pretend the countdown ended long ago
        from datetime import timedelta
        gs = s.get(GameSession, sid)
        gs.acked_at = gs.acked_at - timedelta(seconds=60)
    await device.status()  # IDLE, no session: first sighting
    await device.status()  # still away -> abandoned
    with ctx.db.session() as s:
        gs = s.get(GameSession, sid)
        assert gs.status == FINISHED and gs.end_reason == "abandoned" and gs.score_total is None
    assert (await check(client))["attempts_left"] == 2  # attempt stays used (no refunds)
    # A late result for it is still stored exactly as sent
    rr = await device.result(sid, total=64)
    assert rr.json()["duplicate"] is False
    with ctx.db.session() as s:
        assert s.get(GameSession, sid).score_total == 64


async def test_rate_limit(client, ctx):
    ctx.config.rate_limit_check_per_min = 2
    for _ in range(2):
        assert (await client.post("/api/players/check", json={"phone": "0501234567"})).status_code == 200
    r = await client.post("/api/players/check", json={"phone": "0501234567"})
    assert r.status_code == 429 and r.json()["code"] == "RATE_LIMITED"
