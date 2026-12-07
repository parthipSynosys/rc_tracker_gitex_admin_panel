import pytest

from app.services.raffle import entries_for

from .conftest import admin_token, play, start_session


@pytest.mark.parametrize("best,entries", [(None, 1), (0, 1), (49.9, 1), (50, 2), (89, 2), (90, 3), (100, 3)])
def test_entries_from_best_score(best, entries):
    assert entries_for(best) == entries


async def test_raffle_entries_and_draw(client, device):
    # Best of 3 attempts counts: 40, 95, 60 -> best 95 -> 3 entries
    for total in (40, 95, 60):
        await play(client, device, "Aisha Khan", "0501111111", total=total)
    await play(client, device, "Bilal Baker", "0502222222", total=70)   # 2 entries
    await play(client, device, "Chen Cole", "0503333333", total=30)     # 1 entry
    await play(client, device, "Dana Dunn", "0504444444", total=None)   # played, no score -> 1 entry
    # Rejected start = never played -> not in the raffle
    r = await start_session(client, device, "Emad Ezz", "0505555555", accept=False)
    assert r.status_code == 503

    h = await admin_token(client)
    state = (await client.get("/api/admin/raffle", headers=h)).json()
    by_name = {t["name"]: t["entries"] for t in state["tickets"]}
    assert by_name == {"Aisha Khan": 3, "Bilal Baker": 2, "Chen Cole": 1, "Dana Dunn": 1}
    assert state["total_entries"] == 7 and state["players"] == 4
    assert state["tickets"][0]["name"] == "Aisha Khan" and state["tickets"][0]["best_score"] == 95

    # Draw everyone once: each draw excludes previous winners, then the pool is empty
    winners = []
    for _ in range(4):
        d = await client.post("/api/admin/raffle/draw", json={}, headers=h)
        assert d.status_code == 200, d.text
        winners.append(d.json()["winner"]["name"])
    assert sorted(winners) == ["Aisha Khan", "Bilal Baker", "Chen Cole", "Dana Dunn"]
    assert (await client.post("/api/admin/raffle/draw", json={}, headers=h)).status_code == 409
    # Allowing previous winners again works
    again = await client.post("/api/admin/raffle/draw", json={"exclude_previous_winners": False}, headers=h)
    assert again.status_code == 200
    state = (await client.get("/api/admin/raffle", headers=h)).json()
    assert len(state["winners"]) == 5
    audit = (await client.get("/api/admin/audit?action=raffle_draw", headers=h)).json()
    assert audit["total"] == 5 and "Aisha" not in str(audit)
