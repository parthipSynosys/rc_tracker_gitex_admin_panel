"""Kiosk results popup: all attempts of a player + best score, by session or by phone."""
from .conftest import play, start_session


async def test_session_summary_lists_every_attempt_and_best(client, device):
    sids = [await play(client, device, total=t) for t in (70, 90, 40)]
    r = await client.get(f"/api/sessions/{sids[-1]}/summary")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["display_name"] == "Aisha K."
    assert [(a["attempt"], a["score_total"]) for a in s["attempts"]] == [(1, 70), (2, 90), (3, 40)]
    assert s["best_score"] == 90 and s["best_attempt"] == 2 and s["rank"] == 1
    assert s["attempts_left"] == 0 and s["max_attempts"] == 3
    assert s["raffle_entries"] == 3  # best 90 -> 3 entries, same rule as the draw
    # Any of the player's sessions gives the same summary
    assert (await client.get(f"/api/sessions/{sids[0]}/summary")).json() == s
    assert "phone" not in str(s).lower()


async def test_summary_skips_failed_starts_and_handles_no_score(client, device):
    await play(client, device, total=None)  # sensor off: played, no score
    r = await start_session(client, device, accept=False, reason="busy")  # never ran
    assert r.status_code == 503
    sid = await play(client, device, total=55)
    s = (await client.get(f"/api/sessions/{sid}/summary")).json()
    assert [(a["attempt"], a["score_total"]) for a in s["attempts"]] == [(1, None), (2, 55)]
    assert s["best_score"] == 55 and s["best_attempt"] == 2 and s["attempts_left"] == 1
    assert s["raffle_entries"] == 2


async def test_unknown_session_summary_is_404(client):
    r = await client.get("/api/sessions/00000000-0000-0000-0000-000000000000/summary")
    assert r.status_code == 404


async def test_same_phone_any_format_is_one_player(client, device):
    await play(client, device, name="Aisha Khan", phone="050 123 4567", total=60)
    # Same number typed differently, even with another name: same player, attempt 2
    r = await start_session(client, device, name="Someone Else", phone="+971 50 123 4567")
    assert r.status_code == 201 and r.json()["attempt"] == 2
    s = (await client.get(f"/api/sessions/{r.json()['session_id']}/summary")).json()
    assert s["display_name"] == "Aisha K."  # the name from the first registration is kept


async def test_results_by_phone(client, device):
    for t in (70, 90):
        await play(client, device, total=t)
    r = await client.post("/api/players/results", json={"phone": "+971501234567"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(a["attempt"], a["score_total"]) for a in body["attempts"]] == [(1, 70), (2, 90)]
    assert body["best_score"] == 90 and body["best_attempt"] == 2 and body["attempts_left"] == 1
    assert "display_name" not in body and "name" not in body  # like /players/check: no name by phone

    new = (await client.post("/api/players/results", json={"phone": "0559876543"})).json()
    assert new["attempts"] == [] and new["best_score"] is None and new["attempts_left"] == 3
    assert new["raffle_entries"] == 0 and body["raffle_entries"] == 3

    bad = await client.post("/api/players/results", json={"phone": "12"})
    assert bad.status_code == 422 and bad.json()["code"] == "INVALID_PHONE"


async def test_raffle_entries_match_the_draw(client, device):
    sid = await play(client, device, total=None)  # played without a score: 1 entry
    assert (await client.get(f"/api/sessions/{sid}/summary")).json()["raffle_entries"] == 1
    sid = await play(client, device, total=40)
    assert (await client.get(f"/api/sessions/{sid}/summary")).json()["raffle_entries"] == 1
    sid = await play(client, device, total=50)
    assert (await client.get(f"/api/sessions/{sid}/summary")).json()["raffle_entries"] == 2
