from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import FAILED, GameSession, Player


def get_by_phone(db: Session, phone_e164: str) -> Player | None:
    return db.execute(select(Player).where(Player.phone_e164 == phone_e164)).scalar_one_or_none()


def attempts_used(db: Session, player_id: int) -> int:
    """Every session that is not FAILED uses an attempt (PENDING reserves one)."""
    return db.execute(
        select(func.count()).select_from(GameSession).where(
            GameSession.player_id == player_id, GameSession.status != FAILED
        )
    ).scalar_one()


def attempts_allowed(player: Player | None, max_attempts: int) -> int:
    return max_attempts + (player.extra_attempts if player else 0)


def attempts_left(db: Session, player: Player | None, max_attempts: int) -> tuple[int, int]:
    """Return (left, allowed)."""
    allowed = attempts_allowed(player, max_attempts)
    used = attempts_used(db, player.id) if player else 0
    return max(0, allowed - used), allowed
