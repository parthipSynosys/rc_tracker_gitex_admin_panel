"""Best score per player: highest score_total; ties -> lower elapsed_s, then earlier.

A session with score_total NULL never ranks. Deleted players never appear.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..identity import display_name, mask_phone
from ..models import FINISHED, GameSession, Player

_FAR_FUTURE = datetime.max.replace(tzinfo=timezone.utc)
_INF = float("inf")


@dataclass
class Entry:
    rank: int
    player_id: int
    name: str
    phone_e164: str | None
    best_score: int
    best_time_s: float | None
    session_id: str
    achieved_at: datetime | None

    def public(self) -> dict:
        return {
            "rank": self.rank,
            "display_name": display_name(self.name),
            "phone_masked": mask_phone(self.phone_e164),
            "best_score": self.best_score,
            "best_time_s": self.best_time_s,
        }


def sort_key(score: int, elapsed: float | None, when: datetime | None):
    return (-score, elapsed if elapsed is not None else _INF, when or _FAR_FUTURE)


def compute(db: Session) -> list[Entry]:
    rows = db.execute(
        select(GameSession, Player)
        .join(Player, Player.id == GameSession.player_id)
        .where(
            GameSession.status == FINISHED,
            GameSession.score_total.is_not(None),
            Player.deleted_at.is_(None),
        )
    ).all()
    best: dict[int, tuple[tuple, GameSession, Player]] = {}
    for s, p in rows:
        when = s.ended_at or s.result_received_at or s.created_at
        key = sort_key(s.score_total, s.elapsed_s, when)
        cur = best.get(p.id)
        if cur is None or key < cur[0]:
            best[p.id] = (key, s, p)
    ordered = sorted(best.values(), key=lambda t: (t[0], t[2].id))
    out: list[Entry] = []
    for i, (_, s, p) in enumerate(ordered, start=1):
        out.append(
            Entry(
                rank=i,
                player_id=p.id,
                name=p.name,
                phone_e164=p.phone_e164,
                best_score=s.score_total,
                best_time_s=s.elapsed_s,
                session_id=s.id,
                achieved_at=s.ended_at,
            )
        )
    return out


def top(db: Session, limit: int) -> list[Entry]:
    return compute(db)[:limit]


def rank_of(db: Session, player_id: int) -> Entry | None:
    for e in compute(db):
        if e.player_id == player_id:
            return e
    return None
