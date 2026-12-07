"""Admin API. Roles: admin (everything) and operator (run the event, no PII export/delete/settings)."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import app_settings
from ..auth import ROLES, admin_only, any_staff, audit
from ..context import AppContext, get_ctx
from ..db import utcnow
from ..errors import ApiError
from ..identity import InvalidName, InvalidPhone, clean_name, mask_phone, normalize_phone
from ..models import (
    FAILED,
    FINISHED,
    AdminUser,
    AuditLog,
    DeviceCommand,
    GameSession,
    Player,
)
from ..ratelimit import client_ip
from ..security import create_token, hash_password, verify_password
from ..services import leaderboard, players, raffle
from ..services.game import num

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ---------------------------------------------------------------------- helpers
def phone_for(user: AdminUser, e164: str | None) -> str:
    """Admins see full numbers; operators only the masked form."""
    if e164 is None:
        return "—"
    return e164 if user.role == "admin" else mask_phone(e164)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def today_bounds_utc() -> tuple[datetime, datetime]:
    now_local = datetime.now().astimezone()
    start = datetime.combine(now_local.date(), time.min, tzinfo=now_local.tzinfo)
    return start, start + timedelta(days=1)


def local_day_start(d: date) -> datetime:
    tz = datetime.now().astimezone().tzinfo
    return datetime.combine(d, time.min, tzinfo=tz)


def session_row(gs: GameSession, user: AdminUser) -> dict[str, Any]:
    p = gs.player
    return {
        "id": gs.id,
        "player_id": gs.player_id,
        "player_name": p.name,
        "phone": phone_for(user, p.phone_e164),
        "attempt_no": gs.attempt_no,
        "status": gs.status,
        "device_id": gs.device_id,
        "created_at": iso(gs.created_at),
        "acked_at": iso(gs.acked_at),
        "started_at": iso(gs.started_at),
        "ended_at": iso(gs.ended_at),
        "end_reason": gs.end_reason,
        "elapsed_s": gs.elapsed_s,
        "overtime_s": gs.overtime_s,
        "score_total": num(gs.score_total),
        "score_available": num(gs.score_available),
        "sensor_connected": gs.sensor_connected,
        "distance_cm": gs.distance_cm,
    }


def get_player_or_404(s: Session, player_id: int) -> Player:
    p = s.get(Player, player_id)
    if p is None:
        raise ApiError("NOT_FOUND")
    return p


# ---------------------------------------------------------------------- auth
class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginIn, request: Request, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    ctx.limiter.hit("login", client_ip(request), 10)
    with ctx.db.session() as s:
        u = s.execute(select(AdminUser).where(AdminUser.email == body.email.strip().lower())).scalar_one_or_none()
        if u is None or not u.is_active or not verify_password(body.password, u.password_hash):
            raise ApiError("INVALID_CREDENTIALS", "Wrong email or password.", status=401)
        u.last_login_at = utcnow()
        audit(s, u, "login", ip=client_ip(request))
        token = create_token(ctx.jwt_secret, u.id, u.role, ctx.config.jwt_expire_hours)
        return {"token": token, "user": {"id": u.id, "email": u.email, "role": u.role}}


@router.get("/me")
def me(user: AdminUser = Depends(any_staff)) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "role": user.role}


# ---------------------------------------------------------------------- overview / live
@router.get("/overview")
def overview(user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    device_id = ctx.config.track_device_id
    rt = ctx.hub.devices.get(device_id)
    status = (rt.status if rt else None) or {}
    start, end = today_bounds_utc()
    with ctx.db.session() as s:
        st = app_settings.load(s)
        cur = ctx.game.current(s, device_id)
        if cur and cur.get("session_id"):
            gs = s.get(GameSession, cur["session_id"])
            cur["name"] = gs.player.name
            cur["player_id"] = gs.player_id
            cur["phone"] = phone_for(user, gs.player.phone_e164)
        base = select(GameSession).where(GameSession.created_at >= start, GameSession.created_at < end)
        used = base.where(GameSession.status != FAILED).subquery()
        players_today = s.execute(select(func.count(func.distinct(used.c.player_id)))).scalar_one()
        attempts_today = s.execute(select(func.count()).select_from(used)).scalar_one()
        finished = (
            select(GameSession.score_total)
            .where(
                GameSession.created_at >= start,
                GameSession.created_at < end,
                GameSession.status == FINISHED,
                GameSession.score_total.is_not(None),
            )
            .subquery()
        )
        avg_score, best_score = s.execute(select(func.avg(finished.c.score_total), func.max(finished.c.score_total))).one()
        failed_today = s.execute(
            select(func.count()).select_from(base.where(GameSession.status == FAILED).subquery())
        ).scalar_one()
    return {
        "device": {
            "device_id": device_id,
            "online": ctx.hub.is_online(device_id),
            "last_status_at": iso(rt.last_status_at) if rt else None,
            "last_poll_at": iso(rt.last_poll_at) if rt else None,
            "state": status.get("state"),
            "sensor_connected": status.get("sensor_connected"),
            "camera_ok": status.get("camera_ok"),
            "clock": status.get("clock"),
        },
        "kiosk_open": st.kiosk_open,
        "event_name": st.event_name,
        "current": cur,
        "today": {
            "players": players_today,
            "attempts": attempts_today,
            "failed_starts": failed_today,
            "avg_score": round(avg_score, 1) if avg_score is not None else None,
            "best_score": num(best_score),
        },
    }


class KioskIn(BaseModel):
    open: bool


@router.post("/kiosk")
async def set_kiosk(
    body: KioskIn, request: Request, user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)
) -> dict[str, Any]:
    def _do() -> bool:
        with ctx.db.session() as s:
            new, diff = app_settings.apply_patch(s, app_settings.EventSettingsPatch(kiosk_open=body.open))
            if diff:
                audit(s, user, "kiosk_open" if body.open else "kiosk_close", "settings", "kiosk_open",
                      {"kiosk_open": body.open}, client_ip(request))
            return new.kiosk_open

    value = await run_in_threadpool(_do)
    ctx.hub.broadcast({"type": "kiosk"})
    return {"kiosk_open": value}


@router.post("/sessions/{session_id}/close")
async def close_session(
    session_id: str, request: Request, user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)
) -> dict[str, Any]:
    """Close a stuck COUNTDOWN/RUNNING session (e.g. the track crashed). No score; the attempt stays used."""
    changed = await run_in_threadpool(ctx.game.close_session, session_id, "closed_by_admin")
    if not changed:
        raise ApiError("NOT_ACTIVE", "Session is not active.", status=409)

    def _audit() -> None:
        with ctx.db.session() as s:
            audit(s, user, "session_close", "session", session_id, None, client_ip(request))

    await run_in_threadpool(_audit)
    ctx.game.broadcast_closed(session_id, "closed_by_admin")
    return {"ok": True}


# ---------------------------------------------------------------------- players
def _player_stats(s: Session, ids: list[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    rows = s.execute(
        select(
            GameSession.player_id,
            func.count(),
            func.max(GameSession.created_at),
            func.max(GameSession.score_total),
        )
        .where(GameSession.player_id.in_(ids), GameSession.status != FAILED)
        .group_by(GameSession.player_id)
    ).all()
    return {pid: {"used": c, "last": last, "best": best} for pid, c, last, best in rows}


def _search_filter(q: str, region: str):
    q = q.strip()
    conds = [Player.name.ilike(f"%{q}%")]
    digits = re.sub(r"\D", "", q)
    if len(digits) >= 3:
        try:
            conds.append(Player.phone_e164 == normalize_phone(q, region))
        except InvalidPhone:
            pass
        conds.append(Player.phone_e164.contains(digits.lstrip("0") or digits))
    return or_(*conds)


@router.get("/players")
def list_players(
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    include_deleted: bool = False,
    user: AdminUser = Depends(any_staff),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, Any]:
    with ctx.db.session() as s:
        st = app_settings.load(s)
        stmt = select(Player)
        if not include_deleted:
            stmt = stmt.where(Player.deleted_at.is_(None))
        if q.strip():
            stmt = stmt.where(_search_filter(q, st.default_phone_region))
        total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
        items = s.execute(
            stmt.order_by(Player.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        ).scalars().all()
        stats = _player_stats(s, [p.id for p in items])
        out = []
        for p in items:
            ps = stats.get(p.id, {})
            out.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "phone": phone_for(user, p.phone_e164),
                    "attempts_used": ps.get("used", 0),
                    "attempts_allowed": players.attempts_allowed(p, st.max_attempts),
                    "extra_attempts": p.extra_attempts,
                    "best_score": num(ps.get("best")),
                    "last_played": iso(ps.get("last")),
                    "created_at": iso(p.created_at),
                    "deleted": p.deleted_at is not None,
                }
            )
        return {"items": out, "total": total, "page": page, "page_size": page_size}


@router.get("/players/{player_id}")
def player_detail(player_id: int, user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    with ctx.db.session() as s:
        st = app_settings.load(s)
        p = get_player_or_404(s, player_id)
        left, allowed = players.attempts_left(s, p, st.max_attempts)
        entry = leaderboard.rank_of(s, p.id)
        sessions = []
        for gs in p.sessions:
            row = session_row(gs, user)
            r = gs.result_json or {}
            row["score"] = r.get("score")
            row["counts"] = r.get("counts")
            row["events"] = r.get("events")
            row["clock"] = r.get("clock")
            sessions.append(row)
        return {
            "id": p.id,
            "name": p.name,
            "phone": phone_for(user, p.phone_e164),
            "extra_attempts": p.extra_attempts,
            "attempts_allowed": allowed,
            "attempts_used": players.attempts_used(s, p.id),
            "attempts_left": left,
            "consent_at": iso(p.consent_at),
            "created_at": iso(p.created_at),
            "deleted_at": iso(p.deleted_at),
            "rank": entry.rank if entry else None,
            "best_score": num(entry.best_score) if entry else None,
            "sessions": sessions,
        }


class PlayerPatch(BaseModel):
    name: str


@router.patch("/players/{player_id}")
async def edit_player(
    player_id: int, body: PlayerPatch, request: Request,
    user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx),
) -> dict[str, Any]:
    try:
        name = clean_name(body.name)
    except InvalidName:
        raise ApiError("INVALID_NAME")

    def _do() -> None:
        with ctx.db.session() as s:
            p = get_player_or_404(s, player_id)
            if p.deleted_at is not None:
                raise ApiError("DELETED", "Player data was deleted.", status=409)
            p.name = name
            # Only record that the name changed: the audit log must not keep personal data.
            audit(s, user, "player_rename", "player", player_id, None, client_ip(request))

    await run_in_threadpool(_do)
    ctx.hub.broadcast({"type": "leaderboard"})
    return {"ok": True, "name": name}


@router.post("/players/{player_id}/grant-attempt")
def grant_attempt(
    player_id: int, request: Request, user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)
) -> dict[str, Any]:
    with ctx.db.session() as s:
        st = app_settings.load(s)
        p = get_player_or_404(s, player_id)
        if p.deleted_at is not None:
            raise ApiError("DELETED", "Player data was deleted.", status=409)
        p.extra_attempts += 1
        s.flush()
        audit(s, user, "grant_attempt", "player", player_id, {"extra_attempts": p.extra_attempts}, client_ip(request))
        left, allowed = players.attempts_left(s, p, st.max_attempts)
        return {"extra_attempts": p.extra_attempts, "attempts_allowed": allowed, "attempts_left": left}


@router.delete("/players/{player_id}")
async def delete_player(
    player_id: int, request: Request, user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx)
) -> dict[str, Any]:
    """Remove personal data. Scores stay as anonymous statistics and never appear on the leaderboard."""

    def _do() -> None:
        with ctx.db.session() as s:
            p = get_player_or_404(s, player_id)
            if p.deleted_at is not None:
                return
            if any(gs.status in ("PENDING", "COUNTDOWN", "RUNNING") for gs in p.sessions):
                raise ApiError("PLAYER_ACTIVE", "Player is on the track right now.", status=409)
            p.name = "Deleted player"
            p.phone_e164 = None
            p.consent_at = None
            p.deleted_at = utcnow()
            session_ids = [gs.id for gs in p.sessions]
            if session_ids:
                for cmd in s.execute(select(DeviceCommand).where(DeviceCommand.session_id.in_(session_ids))).scalars():
                    cmd.payload_json = {**cmd.payload_json, "player_name": None}
            audit(s, user, "player_delete", "player", player_id, None, client_ip(request))

    await run_in_threadpool(_do)
    ctx.hub.broadcast({"type": "leaderboard"})
    return {"ok": True}


# ---------------------------------------------------------------------- sessions
@router.get("/sessions")
def list_sessions(
    status: str | None = None,
    q: str = "",
    player_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user: AdminUser = Depends(any_staff),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, Any]:
    with ctx.db.session() as s:
        st = app_settings.load(s)
        stmt = select(GameSession).join(Player, Player.id == GameSession.player_id)
        if status:
            stmt = stmt.where(GameSession.status.in_([x.strip().upper() for x in status.split(",") if x.strip()]))
        if player_id:
            stmt = stmt.where(GameSession.player_id == player_id)
        if q.strip():
            stmt = stmt.where(_search_filter(q, st.default_phone_region))
        if date_from:
            stmt = stmt.where(GameSession.created_at >= local_day_start(date_from))
        if date_to:
            stmt = stmt.where(GameSession.created_at < local_day_start(date_to) + timedelta(days=1))
        total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
        rows = s.execute(
            stmt.order_by(GameSession.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        ).scalars().all()
        return {"items": [session_row(gs, user) for gs in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/sessions/{session_id}")
def session_detail(session_id: str, user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    with ctx.db.session() as s:
        gs = s.get(GameSession, session_id)
        if gs is None:
            raise ApiError("NOT_FOUND")
        row = session_row(gs, user)
        row["result_json"] = gs.result_json
        row["commands"] = [
            {"id": c.id, "payload": c.payload_json, "created_at": iso(c.created_at),
             "delivered_at": iso(c.delivered_at), "cancelled_at": iso(c.cancelled_at)}
            for c in s.execute(select(DeviceCommand).where(DeviceCommand.session_id == gs.id)).scalars()
        ]
        return row


# ---------------------------------------------------------------------- leaderboard
@router.get("/leaderboard")
def admin_leaderboard(
    limit: int = Query(100, ge=1, le=1000), user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)
) -> list[dict[str, Any]]:
    with ctx.db.session() as s:
        return [
            {
                **e.public(),
                "player_id": e.player_id,
                "name": e.name,
                "phone": phone_for(user, e.phone_e164),
                "best_score": num(e.best_score),
                "session_id": e.session_id,
                "achieved_at": iso(e.achieved_at),
            }
            for e in leaderboard.top(s, limit)
        ]


# ---------------------------------------------------------------------- raffle
def _ticket_out(t: raffle.Ticket, user: AdminUser, total: int) -> dict[str, Any]:
    return {
        "player_id": t.player_id,
        "name": t.name,
        "phone": phone_for(user, t.phone_e164),
        "best_score": num(t.best_score),
        "games": t.games,
        "entries": t.entries,
        "chance_pct": round(100.0 * t.entries / total, 1) if total else 0.0,
    }


def _winners(s: Session, user: AdminUser) -> list[dict[str, Any]]:
    out = []
    for a in s.execute(select(AuditLog).where(AuditLog.action == "raffle_draw").order_by(AuditLog.id.desc())).scalars():
        p = s.get(Player, int(a.target_id)) if a.target_id and a.target_id.isdigit() else None
        out.append({
            "player_id": p.id if p else None,
            "name": p.name if p else "Deleted player",
            "phone": phone_for(user, p.phone_e164) if p else "—",
            "entries": (a.details_json or {}).get("entries"),
            "drawn_at": iso(a.created_at),
            "drawn_by": a.admin_email,
        })
    return out


@router.get("/raffle")
def raffle_state(user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    with ctx.db.session() as s:
        ts = raffle.tickets(s)
        total = sum(t.entries for t in ts)
        return {
            "rules": raffle.RULES,
            "players": len(ts),
            "total_entries": total,
            "tickets": [_ticket_out(t, user, total) for t in ts],
            "winners": _winners(s, user),
        }


class DrawIn(BaseModel):
    exclude_previous_winners: bool = True


@router.post("/raffle/draw")
def raffle_draw(
    body: DrawIn, request: Request, user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)
) -> dict[str, Any]:
    with ctx.db.session() as s:
        pool = raffle.tickets(s)
        if body.exclude_previous_winners:
            won = set(raffle.previous_winner_ids(s))
            pool = [t for t in pool if t.player_id not in won]
        total = sum(t.entries for t in pool)
        winner = raffle.draw(pool)
        if winner is None:
            raise ApiError("NO_ENTRIES", "Nobody left to draw.", status=409)
        # Audit keeps only the player id (no personal data), like every other entry.
        audit(s, user, "raffle_draw", "player", winner.player_id,
              {"entries": winner.entries, "pool_entries": total, "pool_players": len(pool)}, client_ip(request))
        return {"winner": _ticket_out(winner, user, total), "pool_players": len(pool), "pool_entries": total}


# ---------------------------------------------------------------------- settings
@router.get("/settings")
def get_settings_(user: AdminUser = Depends(any_staff), ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    return ctx.game.settings().model_dump()


@router.put("/settings")
async def put_settings(
    body: app_settings.EventSettingsPatch, request: Request,
    user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx),
) -> dict[str, Any]:
    def _do() -> dict[str, Any]:
        with ctx.db.session() as s:
            try:
                new, diff = app_settings.apply_patch(s, body)
            except ValueError as e:
                raise ApiError("VALIDATION_ERROR", str(e), status=422)
            if diff:
                audit(s, user, "settings_update", "settings", None,
                      {k: {"old": o, "new": n} for k, (o, n) in diff.items()}, client_ip(request))
            return new.model_dump()

    result = await run_in_threadpool(_do)
    ctx.hub.broadcast({"type": "kiosk"})
    ctx.hub.broadcast({"type": "leaderboard"})
    return result


# ---------------------------------------------------------------------- export
_CSV_RISKY = ("=", "+", "-", "@", "\t", "\r")
_CAT_ORDER = ["braking", "acceleration", "cornering", "time"]


def _cell(v: Any) -> Any:
    if isinstance(v, str) and v.startswith(_CSV_RISKY):
        return "'" + v  # neutralise spreadsheet formulas
    return v


def _csv_response(filename: str, header: list[str], rows: list[list[Any]]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    # BOM so Excel on Windows detects UTF-8 (Arabic names)
    return Response(
        "﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/players.csv")
def export_players(request: Request, user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx)) -> Response:
    with ctx.db.session() as s:
        st = app_settings.load(s)
        ps = s.execute(select(Player).where(Player.deleted_at.is_(None)).order_by(Player.id)).scalars().all()
        stats = _player_stats(s, [p.id for p in ps])
        ranks = {e.player_id: e for e in leaderboard.compute(s)}
        rows = []
        for p in ps:
            x = stats.get(p.id, {})
            e = ranks.get(p.id)
            rows.append([
                p.id, _cell(p.name), p.phone_e164, x.get("used", 0), players.attempts_allowed(p, st.max_attempts),
                p.extra_attempts, num(e.best_score) if e else None, e.best_time_s if e else None,
                e.rank if e else None, iso(x.get("last")), iso(p.consent_at), iso(p.created_at),
            ])
        audit(s, user, "export_players", "export", None, {"rows": len(rows)}, client_ip(request))
    header = ["player_id", "name", "phone_e164", "attempts_used", "attempts_allowed", "extra_attempts",
              "best_score", "best_time_s", "rank", "last_played", "consent_at", "created_at"]
    return _csv_response("players.csv", header, rows)


@router.get("/export/sessions.csv")
def export_sessions(request: Request, user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx)) -> Response:
    with ctx.db.session() as s:
        sessions = s.execute(select(GameSession).order_by(GameSession.created_at)).scalars().all()
        cat_keys: list[str] = []
        count_keys: list[str] = []
        for gs in sessions:
            r = gs.result_json or {}
            for c in (r.get("score") or {}).get("categories") or []:
                k = str(c.get("key"))
                if k not in cat_keys:
                    cat_keys.append(k)
            for typ, levels in (r.get("counts") or {}).items():
                for lvl in (levels or {}):
                    k = f"{typ}_{lvl}"
                    if k not in count_keys:
                        count_keys.append(k)
        cat_keys.sort(key=lambda k: (_CAT_ORDER.index(k) if k in _CAT_ORDER else 99, k))
        base = ["session_id", "player_id", "player_name", "phone_e164", "attempt_no", "status", "created_at",
                "acked_at", "started_at", "ended_at", "end_reason", "elapsed_s", "overtime_s", "clock",
                "score_total", "score_available", "sensor_connected", "distance_cm", "game_number"]
        header = list(base)
        for k in cat_keys:
            header += [f"{k}_kept", f"{k}_available", f"{k}_lost", f"{k}_detail"]
        header += [f"count_{k}" for k in count_keys]
        rows = []
        for gs in sessions:
            p = gs.player
            r = gs.result_json or {}
            cats = {str(c.get("key")): c for c in (r.get("score") or {}).get("categories") or []}
            row = [gs.id, gs.player_id, _cell(p.name), p.phone_e164, gs.attempt_no, gs.status, iso(gs.created_at),
                   iso(gs.acked_at), iso(gs.started_at), iso(gs.ended_at), _cell(gs.end_reason), gs.elapsed_s,
                   gs.overtime_s, _cell(r.get("clock")), num(gs.score_total), num(gs.score_available),
                   gs.sensor_connected, gs.distance_cm, r.get("game_number")]
            for k in cat_keys:
                c = cats.get(k, {})
                row += [c.get("kept"), c.get("available"), c.get("lost"), _cell(c.get("detail"))]
            counts = r.get("counts") or {}
            for k in count_keys:
                typ, lvl = k.split("_", 1)
                row.append((counts.get(typ) or {}).get(lvl))
            rows.append(row)
        audit(s, user, "export_sessions", "export", None, {"rows": len(rows)}, client_ip(request))
    return _csv_response("sessions.csv", header, rows)


# ---------------------------------------------------------------------- audit log
@router.get("/audit")
def audit_log(
    action: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    user: AdminUser = Depends(admin_only),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, Any]:
    with ctx.db.session() as s:
        stmt = select(AuditLog)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
        rows = s.execute(
            stmt.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
        ).scalars().all()
        return {
            "items": [
                {"id": a.id, "created_at": iso(a.created_at), "admin_email": a.admin_email, "action": a.action,
                 "target_type": a.target_type, "target_id": a.target_id, "details": a.details_json, "ip": a.ip}
                for a in rows
            ],
            "total": total,
        }


# ---------------------------------------------------------------------- staff users
class UserIn(BaseModel):
    email: str = Field(min_length=1, max_length=200)  # any username or email
    password: str = Field(min_length=8, max_length=200)
    role: Literal["admin", "operator"] = "operator"


class UserPatch(BaseModel):
    role: Literal["admin", "operator"] | None = None
    is_active: bool | None = None
    password: str | None = Field(None, min_length=8, max_length=200)


def _user_out(u: AdminUser) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "role": u.role, "is_active": u.is_active,
            "created_at": iso(u.created_at), "last_login_at": iso(u.last_login_at)}


@router.get("/users")
def list_users(user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx)) -> list[dict[str, Any]]:
    with ctx.db.session() as s:
        return [_user_out(u) for u in s.execute(select(AdminUser).order_by(AdminUser.id)).scalars()]


@router.post("/users", status_code=201)
def create_user(body: UserIn, request: Request, user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    with ctx.db.session() as s:
        email = body.email.strip().lower()
        if s.execute(select(AdminUser).where(AdminUser.email == email)).scalar_one_or_none():
            raise ApiError("EXISTS", "A user with this email exists.", status=409)
        u = AdminUser(email=email, password_hash=hash_password(body.password), role=body.role, is_active=True)
        s.add(u)
        s.flush()
        audit(s, user, "user_create", "admin_user", u.id, {"email": email, "role": body.role}, client_ip(request))
        return _user_out(u)


@router.patch("/users/{user_id}")
def update_user(
    user_id: int, body: UserPatch, request: Request, user: AdminUser = Depends(admin_only), ctx: AppContext = Depends(get_ctx)
) -> dict[str, Any]:
    with ctx.db.session() as s:
        u = s.get(AdminUser, user_id)
        if u is None:
            raise ApiError("NOT_FOUND")
        if u.id == user.id and (body.is_active is False or (body.role and body.role != "admin")):
            raise ApiError("SELF_LOCKOUT", "You can't demote or deactivate yourself.", status=409)
        details: dict[str, Any] = {}
        if body.role is not None and body.role in ROLES:
            u.role = body.role
            details["role"] = body.role
        if body.is_active is not None:
            u.is_active = body.is_active
            details["is_active"] = body.is_active
        if body.password:
            u.password_hash = hash_password(body.password)
            details["password"] = "changed"
        audit(s, user, "user_update", "admin_user", u.id, details, client_ip(request))
        return _user_out(u)
