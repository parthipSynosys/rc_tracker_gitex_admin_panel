from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .. import app_settings
from ..context import AppContext, get_ctx
from ..errors import ApiError
from ..ratelimit import client_ip
from ..services import leaderboard

router = APIRouter(prefix="/api", tags=["kiosk"])


class PhoneIn(BaseModel):
    phone: str = ""


class SessionIn(BaseModel):
    name: str = ""
    phone: str = ""
    consent: bool = False


@router.get("/kiosk/state")
def kiosk_state(ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    return ctx.game.kiosk_state()


@router.post("/players/check")
def check_player(body: PhoneIn, request: Request, ctx: AppContext = Depends(get_ctx)) -> dict[str, int]:
    ctx.limiter.hit("check", client_ip(request), ctx.config.rate_limit_check_per_min)
    return ctx.game.check_player(body.phone)


@router.post("/sessions", status_code=201)
async def create_session(body: SessionIn, request: Request, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    ctx.limiter.hit("sessions", client_ip(request), ctx.config.rate_limit_sessions_per_min)
    return await ctx.game.create_session(body.name, body.phone, body.consent)


@router.post("/players/results")
def player_results(body: PhoneIn, request: Request, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """A returning player's played attempts + best score, by phone (no name, like /players/check)."""
    ctx.limiter.hit("results", client_ip(request), ctx.config.rate_limit_check_per_min)
    return ctx.game.phone_results(body.phone)


@router.get("/sessions/{session_id}/summary")
def get_session_summary(session_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """All attempts of this session's player and their best score (kiosk popup)."""
    summary = ctx.game.session_summary(session_id)
    if summary is None:
        raise ApiError("NOT_FOUND")
    return summary


@router.post("/sessions/{session_id}/end")
def end_session(session_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Play again during overtime: the track ends this game now, its result is stored as usual."""
    return ctx.game.end_session(session_id)


@router.get("/sessions/{session_id}")
def get_session(session_id: str, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """Public result view. The session id is an unguessable UUID; no personal data is returned."""
    view = ctx.game.session_view(session_id)
    if view is None:
        raise ApiError("NOT_FOUND")
    return view


@router.get("/leaderboard")
def get_leaderboard(
    limit: int | None = Query(None, ge=1, le=100), ctx: AppContext = Depends(get_ctx)
) -> list[dict[str, Any]]:
    with ctx.db.session() as s:
        if limit is None:
            limit = app_settings.load(s).leaderboard_size
        return [e.public() for e in leaderboard.top(s, limit)]
