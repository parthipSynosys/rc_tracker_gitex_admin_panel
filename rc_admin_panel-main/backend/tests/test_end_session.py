"""Kiosk "Play again" during overtime: the track is asked to end the running game, then the next attempt starts."""
from .conftest import start_session


async def test_play_again_in_overtime_ends_the_game_then_next_attempt(client, device):
    r = await start_session(client, device)
    sid = r.json()["session_id"]

    # Still in normal time: not allowed, nothing sent to the track
    await device.status(sid, "RUNNING", clock="0:05", elapsed_s=25.0)
    nope = await client.post(f"/api/sessions/{sid}/end")
    assert nope.status_code == 409 and nope.json()["code"] == "NOT_IN_OVERTIME"
    assert await device.poll(wait=0) is None

    # Overtime: one end_session command, even if pressed twice
    await device.status(sid, "OVERTIME", clock="-0:04", elapsed_s=34.0)
    assert (await client.post(f"/api/sessions/{sid}/end")).json() == {"ok": True}
    assert (await client.post(f"/api/sessions/{sid}/end")).status_code == 200
    cmd = await device.poll(wait=1)
    assert cmd == {"type": "end_session", "session_id": sid, "reason": "play_again"}
    assert await device.poll(wait=0) is None

    # The track ends the game and posts its result as usual: attempt 1 is stored with its score
    rr = await device.result(sid, total=71, end_reason="button", elapsed=34.0, overtime_s=4.0, clock="-0:04")
    assert rr.status_code == 200
    await device.status()
    view = (await client.get(f"/api/sessions/{sid}")).json()
    assert view["status"] == "FINISHED" and view["score_total"] == 71

    # Next attempt from the kiosk
    nxt = await start_session(client, device)
    assert nxt.status_code == 201 and nxt.json()["attempt"] == 2

    # Too late: the game is over
    late = await client.post(f"/api/sessions/{sid}/end")
    assert late.status_code == 409


async def test_end_command_dropped_if_the_game_ended_before_pickup(client, device):
    sid = (await start_session(client, device)).json()["session_id"]
    await device.status(sid, "OVERTIME", clock="-0:02", elapsed_s=32.0)
    assert (await client.post(f"/api/sessions/{sid}/end")).status_code == 200
    await device.result(sid, total=60)  # reached FINISH before the track polled
    await device.status()
    assert await device.poll(wait=0) is None


async def test_end_unknown_session_is_404(client):
    r = await client.post("/api/sessions/00000000-0000-0000-0000-000000000000/end")
    assert r.status_code == 404
