from datetime import datetime, timedelta, timezone

from .conftest import play


async def test_leaderboard_ties_and_nulls(client, device):
    t0 = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    await play(client, device, "Alice Adams", "0501111111", total=80, elapsed=30.0, ended_at=t0)
    await play(client, device, "Bilal Baker", "0502222222", total=80, elapsed=28.0, ended_at=t0 + timedelta(minutes=5))
    # Same score and time as Bilal, but later -> below Bilal
    await play(client, device, "Chen Cole", "0503333333", total=80, elapsed=28.0, ended_at=t0 + timedelta(minutes=9))
    # No sensor -> total null -> never ranks
    await play(client, device, "Dana Dunn", "0504444444", total=None, elapsed=20.0)
    # Best of several attempts counts
    await play(client, device, "Emad Ezz", "0505555555", total=50, elapsed=25.0)
    await play(client, device, "Emad Ezz", "0505555555", total=90, elapsed=35.0)

    lb = (await client.get("/api/leaderboard?limit=10")).json()
    assert [e["display_name"] for e in lb] == ["Emad E.", "Bilal B.", "Chen C.", "Alice A."]
    assert [e["rank"] for e in lb] == [1, 2, 3, 4]
    assert lb[0] == {"rank": 1, "display_name": "Emad E.", "phone_masked": "+971 •• ••• 5555",
                     "best_score": 90, "best_time_s": 35.0}
    assert all("Dana" not in e["display_name"] for e in lb)
    # phone never exposed beyond last 4 digits
    assert "0505555555" not in str(lb) and "505555555" not in str(lb)

    assert len((await client.get("/api/leaderboard?limit=2")).json()) == 2
