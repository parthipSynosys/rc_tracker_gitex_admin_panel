"""Raffle draw: entries from each player's best score (the device's score, never recomputed).

    best score  < 50  -> 1 entry
    best score 50-89  -> 2 entries
    best score >= 90  -> 3 entries
    played, but no score recorded (e.g. sensor off) -> 1 entry

Only players who actually played (at least one FINISHED session) and were not deleted take part.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import FINISHED, AuditLog, GameSession, Player

RULES = [
    {"label": "Best score below 50", "entries": 1},
    {"label": "Best score 50 - 89", "entries": 2},
    {"label": "Best score 90 or more", "entries": 3},
    {"label": "Played but no score recorded", "entries": 1},
]

_rng = secrets.SystemRandom()


def entries_for(best: float | None) -> int:
    if best is None or best < 50:
        return 1
    if best < 90:
        return 2
    return 3


@dataclass
class Ticket:
    player_id: int
    name: str
    phone_e164: str | None
    best_score: float | None
    games: int
    entries: int


def tickets(db: Session) -> list[Ticket]:
    rows = db.execute(
        select(Player, func.max(GameSession.score_total), func.count(GameSession.id))
        .join(GameSession, GameSession.player_id == Player.id)
        .where(GameSession.status == FINISHED, Player.deleted_at.is_(None))
        .group_by(Player.id)
    ).all()
    out = [Ticket(p.id, p.name, p.phone_e164, best, n, entries_for(best)) for p, best, n in rows]
    out.sort(key=lambda t: (-t.entries, -(t.best_score if t.best_score is not None else -1), t.name.lower()))
    return out


def previous_winner_ids(db: Session) -> list[int]:
    ids: list[int] = []
    for a in db.execute(select(AuditLog).where(AuditLog.action == "raffle_draw").order_by(AuditLog.id)).scalars():
        try:
            ids.append(int(a.target_id))
        except (TypeError, ValueError):
            continue
    return ids


def draw(pool: list[Ticket]) -> Ticket | None:
    """Weighted random pick (cryptographically secure); each entry is one ticket."""
    total = sum(t.entries for t in pool)
    if total <= 0:
        return None
    n = _rng.randrange(total)
    for t in pool:
        if n < t.entries:
            return t
        n -= t.entries
    return pool[-1]
