"""Session lifecycle and the device protocol.

The backend never computes or changes a score: it stores what the device sends.

Lifecycle:
  POST /api/sessions -> PENDING (attempt reserved, command queued, long-poll woken)
  POST /api/device/start_request (track START button, player still on the kiosk result
                       screen) -> PENDING for that player's next attempt, same as "Play again"
  device ack accepted:true within ack_timeout_s -> COUNTDOWN  (attempt is now used)
  device ack accepted:false / no ack           -> FAILED     (attempt NOT used)
  device status RUNNING/OVERTIME for session   -> RUNNING
  device result                                 -> FINISHED   (stored verbatim)
  device clearly left the session (IDLE / other session) for abandon_grace_s,
  or an admin closes it                         -> FINISHED with no score (attempt stays used)
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .. import app_settings
from ..config import Settings
from ..db import Database, utcnow
from ..errors import ApiError
from ..hub import AckResult, Hub
from ..identity import InvalidName, InvalidPhone, clean_name, display_name, normalize_phone
from ..models import (
    ACTIVE_STATUSES,
    COUNTDOWN,
    FAILED,
    FINISHED,
    PENDING,
    RUNNING,
    DeviceCommand,
    DeviceState,
    GameSession,
    Player,
)
from ..schemas.device import GAME_STATES, AckIn, ResultIn, StartSessionCommand, StatusIn
from . import leaderboard, players, raffle

log = logging.getLogger("app.game")

END_SESSION = "end_session"  # device command: end this running game now (kiosk Play again in overtime)
END_COMMAND_TTL_S = 15       # an end_session command not picked up by then is dropped


def num(v: float | None) -> float | int | None:
    """82.0 -> 82 for display; keeps non-integral values exactly."""
    if v is None:
        return None
    return int(v) if float(v).is_integer() else v


class Game:
    def __init__(self, config: Settings, db: Database, hub: Hub):
        self.config = config
        self.db = db
        self.hub = hub
        self._unknown_logged: set[str] = set()
        self._tasks: set[asyncio.Task[Any]] = set()  # strong refs for background ack waits

    # ------------------------------------------------------------------ helpers
    def settings(self) -> app_settings.EventSettings:
        with self.db.session() as s:
            return app_settings.load(s)

    def _active_session(self, s: Session, device_id: str) -> GameSession | None:
        return s.execute(
            select(GameSession)
            .where(GameSession.device_id == device_id, GameSession.status.in_(ACTIVE_STATUSES))
            .order_by(GameSession.created_at.desc())
        ).scalars().first()

    def device_in_game(self, device_id: str) -> bool:
        rt = self.hub.devices.get(device_id)
        return bool(
            rt and rt.status and self.hub.is_online(device_id) and rt.status.get("state") in GAME_STATES
        )

    # ------------------------------------------------------------------ kiosk
    def check_player(self, phone_raw: str) -> dict[str, int]:
        st = self.settings()
        try:
            phone = normalize_phone(phone_raw, st.default_phone_region)
        except InvalidPhone:
            raise ApiError("INVALID_PHONE")
        with self.db.session() as s:
            p = players.get_by_phone(s, phone)
            left, allowed = players.attempts_left(s, p, st.max_attempts)
        return {"attempts_left": left, "max_attempts": allowed}

    async def create_session(self, name_raw: str, phone_raw: str, consent: bool) -> dict[str, Any]:
        st = await run_in_threadpool(self.settings)
        try:
            name = clean_name(name_raw)
        except InvalidName:
            raise ApiError("INVALID_NAME")
        try:
            phone = normalize_phone(phone_raw, st.default_phone_region)
        except InvalidPhone:
            raise ApiError("INVALID_PHONE")
        if consent is not True:
            raise ApiError("CONSENT_REQUIRED")
        if not st.kiosk_open:
            raise ApiError("KIOSK_CLOSED")

        # Definitive answer for players with no chances, regardless of track state.
        def _precheck() -> int:
            with self.db.session() as s:
                left, _ = players.attempts_left(s, players.get_by_phone(s, phone), st.max_attempts)
                return left

        if await run_in_threadpool(_precheck) <= 0:
            raise ApiError("NO_ATTEMPTS_LEFT")

        device_id = self.config.track_device_id
        rt = self.hub.device(device_id)
        if not self.hub.is_online(device_id):
            raise ApiError("DEVICE_OFFLINE")
        if rt.lock.locked() or self.device_in_game(device_id):
            raise ApiError("TRACK_BUSY")

        async with rt.lock:
            reserved = await run_in_threadpool(self._reserve, device_id, name, phone, st)
            fut = self._queue_start(device_id, reserved)

        ok, ack = await self._await_start(reserved, fut)
        if ok:
            return {
                "session_id": reserved["session_id"],
                "attempt": reserved["attempt"],
                "max_attempts": reserved["allowed"],
                "attempts_left_after": reserved["left_after"],
                "countdown_s": st.countdown_s,
            }
        if ack is None:
            raise ApiError("DEVICE_OFFLINE", "The track did not respond. Please try again.", reason="ack_timeout")
        raise ApiError("DEVICE_REJECTED", reason=ack.reason or "unknown")

    def _queue_start(self, device_id: str, reserved: dict[str, Any]) -> asyncio.Future[AckResult]:
        """Call while holding the device lock, right after a reservation committed."""
        fut = self.hub.expect_ack(reserved["session_id"])
        self.hub.wake(device_id)
        self._broadcast_session_event("pending", reserved)
        return fut

    async def _await_start(
        self, reserved: dict[str, Any], fut: asyncio.Future[AckResult]
    ) -> tuple[bool, AckResult | None]:
        """Wait for the device ack: PENDING -> COUNTDOWN, or FAILED (attempt not used).

        Returns (started, ack); ack is None when the device did not answer in time.
        """
        session_id = reserved["session_id"]
        try:
            ack: AckResult | None = await asyncio.wait_for(asyncio.shield(fut), self.config.ack_timeout_s)
        except (asyncio.TimeoutError, TimeoutError):
            ack = None
        finally:
            self.hub.drop_ack(session_id)

        if ack is not None and ack.accepted:
            if await run_in_threadpool(self._mark_acked, session_id):
                self._broadcast_session_event("countdown", reserved)
                return True, ack
            ack = AckResult(False, "session_changed")

        reason = "ack_timeout" if ack is None else f"rejected:{ack.reason or 'unknown'}"
        await run_in_threadpool(self._mark_failed, session_id, reason)
        self._broadcast_session_event("failed", {**reserved, "reason": reason})
        if ack is None:
            log.warning("session %s: no device ack within %.1fs", session_id, self.config.ack_timeout_s)
        else:
            log.info("session %s rejected by device: %s", session_id, ack.reason)
        return False, ack

    def _reserve(self, device_id: str, name: str, phone: str, st: app_settings.EventSettings) -> dict[str, Any]:
        """One DB transaction: upsert player, check attempts & track, insert PENDING session + command."""
        try:
            with self.db.session() as s:
                if self._active_session(s, device_id) is not None:
                    raise ApiError("TRACK_BUSY")
                p = players.get_by_phone(s, phone)
                now = utcnow()
                if p is None:
                    p = Player(name=name, phone_e164=phone, consent_at=now, created_at=now)
                    s.add(p)
                    s.flush()
                elif p.consent_at is None:
                    p.consent_at = now
                reserved = self._insert_session(s, device_id, p, st, now)
                if reserved is None:
                    raise ApiError("NO_ATTEMPTS_LEFT")
                return reserved
        except IntegrityError:
            # Partial unique indexes: another active session on this track / attempt taken.
            raise ApiError("TRACK_BUSY")

    def _insert_session(
        self, s: Session, device_id: str, p: Player, st: app_settings.EventSettings, now: datetime
    ) -> dict[str, Any] | None:
        """Insert the player's next PENDING session + its start_session command; None if no attempts left."""
        used = players.attempts_used(s, p.id)
        allowed = players.attempts_allowed(p, st.max_attempts)
        if used >= allowed:
            return None
        attempt = used + 1
        gs = GameSession(player_id=p.id, device_id=device_id, attempt_no=attempt, status=PENDING, created_at=now)
        s.add(gs)
        s.flush()
        cmd = StartSessionCommand(
            session_id=gs.id,
            player_name=display_name(p.name),
            attempt=attempt,
            max_attempts=allowed,
            countdown_s=st.countdown_s,
        )
        s.add(DeviceCommand(device_id=device_id, session_id=gs.id, payload_json=cmd.model_dump(), created_at=now))
        return {
            "session_id": gs.id,
            "player_id": p.id,
            "name": p.name,
            "driver": display_name(p.name),
            "attempt": attempt,
            "allowed": allowed,
            "left_after": allowed - attempt,
        }

    # ------------------------------------------------------------------ device: START button
    async def start_request(self, device_id: str) -> dict[str, Any]:
        """The track's START button: give the track to the player still on the kiosk result screen.

        Queues that player's next session exactly like the kiosk's "Play again" (same attempt
        counting, same command, same ack handling). Otherwise says why not, so the device can
        fall back to a local (unsaved) game.
        """
        st = await run_in_threadpool(self.settings)
        if not st.kiosk_open:
            return {"queued": False, "reason": "kiosk_closed"}
        rt = self.hub.device(device_id)
        if rt.lock.locked() or self.device_in_game(device_id):
            return {"queued": False, "reason": "busy"}

        async with rt.lock:
            reserved = await run_in_threadpool(self._reserve_next, device_id, st)
            if "reason" in reserved:
                return {"queued": False, "reason": reserved["reason"]}
            fut = self._queue_start(device_id, reserved)

        # Nobody is waiting on an HTTP response for the ack: finish the start in the background.
        task = asyncio.create_task(self._await_start(reserved, fut))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        log.info(
            "START on %s: queued attempt %d for player %d (after session %s)",
            device_id, reserved["attempt"], reserved["player_id"], reserved["previous_session_id"],
        )
        return {"queued": True, "session_id": reserved["session_id"]}

    def _reserve_next(self, device_id: str, st: app_settings.EventSettings) -> dict[str, Any]:
        """One DB transaction: find the player waiting on the result screen and reserve their next attempt.

        Returns the reservation (with "previous_session_id") or {"reason": ...}.
        """
        now = utcnow()
        try:
            with self.db.session() as s:
                if self._active_session(s, device_id) is not None:
                    return {"reason": "busy"}
                # FAILED sessions never ran (attempt not used), so they don't end the result screen...
                last = s.execute(
                    select(GameSession)
                    .where(GameSession.device_id == device_id, GameSession.status != FAILED)
                    .order_by(GameSession.created_at.desc())
                    .limit(1)
                ).scalars().first()
                if last is None or last.status != FINISHED:
                    return {"reason": "no_waiting_player"}
                ended = last.result_received_at or last.ended_at  # server clock where possible
                if ended is None or now - ended > timedelta(seconds=st.result_screen_s + 10):
                    return {"reason": "no_waiting_player"}
                # ...unless someone else tried to register since: then the kiosk has moved on.
                other = s.execute(
                    select(GameSession.id).where(
                        GameSession.device_id == device_id,
                        GameSession.created_at > last.created_at,
                        GameSession.player_id != last.player_id,
                    ).limit(1)
                ).first()
                p = last.player
                if other is not None or p.deleted_at is not None:
                    return {"reason": "no_waiting_player"}
                reserved = self._insert_session(s, device_id, p, st, now)
                if reserved is None:
                    return {"reason": "no_attempts_left"}
                return {**reserved, "previous_session_id": last.id}
        except IntegrityError:
            return {"reason": "busy"}

    def _mark_acked(self, session_id: str) -> bool:
        with self.db.session() as s:
            res = s.execute(
                update(GameSession)
                .where(GameSession.id == session_id, GameSession.status == PENDING)
                .values(status=COUNTDOWN, acked_at=utcnow())
            )
            return res.rowcount == 1

    def _mark_failed(self, session_id: str, reason: str) -> None:
        now = utcnow()
        with self.db.session() as s:
            s.execute(
                update(GameSession)
                .where(GameSession.id == session_id, GameSession.status == PENDING)
                .values(status=FAILED, ended_at=now, end_reason=reason[:64])
            )
            # A command not yet picked up must never be delivered later.
            s.execute(
                update(DeviceCommand)
                .where(
                    DeviceCommand.session_id == session_id,
                    DeviceCommand.delivered_at.is_(None),
                    DeviceCommand.cancelled_at.is_(None),
                )
                .values(cancelled_at=now)
            )

    # ------------------------------------------------------------------ device: commands
    async def next_command(
        self, device_id: str, wait_s: float, is_disconnected: Callable[[], Awaitable[bool]] | None = None
    ) -> dict[str, Any] | None:
        rt = self.hub.device(device_id)
        rt.last_poll_at = utcnow()
        deadline = time.monotonic() + max(0.0, min(wait_s, self.config.long_poll_max_s))
        while True:
            rt.command_event.clear()  # clear before checking: no lost wake-ups
            if is_disconnected is not None and await is_disconnected():
                return None  # never hand a command to a poll nobody is listening to any more
            cmd = await run_in_threadpool(self._claim_command, device_id)
            if cmd is not None:
                return cmd
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                await asyncio.wait_for(rt.command_event.wait(), remaining)
            except (asyncio.TimeoutError, TimeoutError):
                pass

    def _claim_command(self, device_id: str) -> dict[str, Any] | None:
        now = utcnow()
        stale_before = now - timedelta(seconds=self.config.ack_timeout_s + 1)
        with self.db.session() as s:
            rows = s.execute(
                select(DeviceCommand, GameSession.status, GameSession.created_at)
                .join(GameSession, GameSession.id == DeviceCommand.session_id, isouter=True)
                .where(
                    DeviceCommand.device_id == device_id,
                    DeviceCommand.delivered_at.is_(None),
                    DeviceCommand.cancelled_at.is_(None),
                )
                .order_by(DeviceCommand.id)
            ).all()
            for cmd, status, created in rows:
                if (cmd.payload_json or {}).get("type") == END_SESSION:
                    # Kiosk "Play again" in overtime: only while that game still runs, and only if fresh.
                    if status != RUNNING or cmd.created_at < now - timedelta(seconds=END_COMMAND_TTL_S):
                        cmd.cancelled_at = now
                        continue
                elif status != PENDING or (created is not None and created < stale_before):
                    cmd.cancelled_at = now
                    continue
                res = s.execute(
                    update(DeviceCommand)
                    .where(DeviceCommand.id == cmd.id, DeviceCommand.delivered_at.is_(None))
                    .values(delivered_at=now)
                )
                if res.rowcount == 1:
                    return dict(cmd.payload_json)
        return None

    # ------------------------------------------------------------------ kiosk: Play again in overtime
    def end_session(self, session_id: str) -> dict[str, Any]:
        """Kiosk "Play again" during overtime: ask the track to end this game now (like its END button).
        The game's result is posted by the device as usual; the kiosk then starts the next attempt."""
        with self.db.session() as s:
            gs = s.get(GameSession, session_id)
            if gs is None:
                raise ApiError("NOT_FOUND")
            device_id = gs.device_id
            rt = self.hub.devices.get(device_id)
            status = (rt.status if rt else None) or {}
            if not (gs.status == RUNNING and self.hub.is_online(device_id)
                    and status.get("session_id") == session_id and status.get("state") == "OVERTIME"):
                raise ApiError("NOT_IN_OVERTIME")
            queued = s.execute(
                select(DeviceCommand.id).where(
                    DeviceCommand.session_id == session_id,
                    DeviceCommand.delivered_at.is_(None),
                    DeviceCommand.cancelled_at.is_(None),
                )
            ).first()
            if queued is None:  # pressed twice: one command is enough
                s.add(DeviceCommand(device_id=device_id, session_id=session_id, created_at=utcnow(),
                                    payload_json={"type": END_SESSION, "session_id": session_id,
                                                  "reason": "play_again"}))
        self.hub.wake(device_id)
        log.info("session %s: Play again pressed in overtime - asking the track to end it", session_id)
        return {"ok": True}

    # ------------------------------------------------------------------ device: ack
    def handle_ack(self, body: AckIn) -> tuple[int, dict[str, Any]]:
        if self.hub.resolve_ack(body.session_id, AckResult(body.accepted, body.reason)):
            return 200, {"ok": True}
        log.warning(
            "ack for session %s (accepted=%s) arrived with no request waiting - ignored",
            body.session_id, body.accepted,
        )
        return 409, {"code": "NO_PENDING_SESSION", "message": "No session is waiting for this ack."}

    # ------------------------------------------------------------------ device: status
    async def handle_status(self, body: StatusIn) -> dict[str, Any]:
        device_id = body.device_id
        rt = self.hub.device(device_id)
        was_online = self.hub.is_online(device_id)
        now = utcnow()
        payload = body.model_dump(mode="json")
        rt.last_status_mono = time.monotonic()
        rt.last_status_at = now
        rt.status = payload
        rt.online = True

        info = await run_in_threadpool(self._apply_status, body, payload, now)

        if info.get("abandon_check"):
            await self._maybe_abandon(device_id, info)
        else:
            rt.away_since_mono = None

        if not was_online:
            self._broadcast_device(device_id)
        public, admin = self._status_messages(device_id, payload, info)
        self.hub.broadcast(public, admin)
        return {"ok": True}

    def _apply_status(self, body: StatusIn, payload: dict[str, Any], now: datetime) -> dict[str, Any]:
        info: dict[str, Any] = {}
        with self.db.session() as s:
            ds = s.get(DeviceState, body.device_id)
            if ds is None:
                ds = DeviceState(device_id=body.device_id)
                s.add(ds)
            ds.last_status_at = now
            ds.status_json = payload

            active = self._active_session(s, body.device_id)
            if body.session_id:
                gs = s.get(GameSession, body.session_id)
                if gs is None:
                    if body.session_id not in self._unknown_logged:
                        self._unknown_logged.add(body.session_id)
                        log.warning("status for unknown session_id %s - ignored", body.session_id)
                elif gs.status == COUNTDOWN and body.state in ("RUNNING", "OVERTIME"):
                    gs.status = RUNNING
                    gs.started_at = now
            if active is not None:
                st = app_settings.load(s)
                info.update(
                    session_id=active.id,
                    status=active.status,
                    player_id=active.player_id,
                    name=active.player.name,
                    driver=display_name(active.player.name),
                    attempt=active.attempt_no,
                    allowed=players.attempts_allowed(active.player, st.max_attempts),
                )
                # The device is reporting something other than our session (e.g. IDLE after a
                # cancelled countdown or a crash/restart) well after the countdown should be over.
                away = body.session_id != active.id and body.state not in GAME_STATES
                if (
                    away
                    and active.status in (COUNTDOWN, RUNNING)
                    and active.acked_at is not None
                    and now - active.acked_at > timedelta(seconds=st.countdown_s + 5)
                ):
                    info["abandon_check"] = True
        return info

    async def _maybe_abandon(self, device_id: str, info: dict[str, Any]) -> None:
        rt = self.hub.device(device_id)
        mono = time.monotonic()
        if rt.away_since_mono is None:
            rt.away_since_mono = mono
            return
        if mono - rt.away_since_mono < self.config.abandon_grace_s:
            return
        rt.away_since_mono = None
        changed = await run_in_threadpool(self.close_session, info["session_id"], "abandoned")
        if changed:
            log.warning("session %s closed as abandoned: device reported idle", info["session_id"])
            self.broadcast_closed(info["session_id"], "abandoned")

    def close_session(self, session_id: str, reason: str) -> bool:
        """End an active (acked) session without a score. The attempt stays used."""
        with self.db.session() as s:
            res = s.execute(
                update(GameSession)
                .where(GameSession.id == session_id, GameSession.status.in_((COUNTDOWN, RUNNING)))
                .values(status=FINISHED, ended_at=utcnow(), end_reason=reason[:64])
            )
            return res.rowcount == 1

    def broadcast_closed(self, session_id: str, reason: str) -> None:
        """Call on the event loop after close_session() returned True."""
        self.hub.broadcast({"type": "session", "event": "closed", "session_id": session_id, "reason": reason})
        self.hub.broadcast({"type": "kiosk"})

    # ------------------------------------------------------------------ device: results
    def handle_result(self, body: ResultIn, raw: dict[str, Any]) -> tuple[int, dict[str, Any], dict[str, Any] | None]:
        """Returns (status_code, response_body, info_for_broadcast_or_None)."""
        with self.db.session() as s:
            gs = s.get(GameSession, body.session_id)
            if gs is None:
                log.warning("result for unknown session_id %s from %s - ignored", body.session_id, body.device_id)
                return 200, {"ok": False, "ignored": True, "reason": "unknown_session"}, None
            if gs.device_id != body.device_id:
                log.warning("result for session %s from wrong device %s", body.session_id, body.device_id)
                return 409, {"code": "DEVICE_MISMATCH", "message": "Session belongs to another device."}, None
            if gs.result_json is not None:
                return 200, {"ok": True, "duplicate": True}, None
            if gs.status == FAILED:
                # Never counted (no ack in time / rejected). Keep the payload for staff, change nothing else.
                gs.result_json = raw
                gs.result_received_at = utcnow()
                log.warning("result for FAILED session %s stored for reference only", gs.id)
                return 200, {"ok": False, "ignored": True, "reason": "session_failed"}, None

            score = body.score
            gs.status = FINISHED
            gs.started_at = body.started_at or gs.started_at
            gs.ended_at = body.ended_at or utcnow()
            gs.end_reason = (body.end_reason or "finish")[:64]
            gs.elapsed_s = body.elapsed_s
            gs.overtime_s = body.overtime_s
            gs.score_total = score.total if score else None
            gs.score_available = score.available if score else None
            gs.sensor_connected = body.sensor_connected
            gs.distance_cm = body.distance_cm
            gs.result_json = raw
            gs.result_received_at = utcnow()
            s.flush()
            info = {"session_id": gs.id, "player_id": gs.player_id, "driver": display_name(gs.player.name),
                    "name": gs.player.name, "score_total": num(gs.score_total)}
        return 200, {"ok": True, "duplicate": False}, info

    def after_result(self, info: dict[str, Any]) -> None:
        """Runs on the event loop (hub objects are not thread-safe)."""
        # A result before the ack (should not happen) still means the game was played.
        self.hub.resolve_ack(info["session_id"], AckResult(True))
        msg = {"type": "result", "session_id": info["session_id"], "driver": info["driver"],
               "score_total": info["score_total"]}
        self.hub.broadcast(msg, {**msg, "name": info["name"], "player_id": info["player_id"]})
        self.hub.broadcast({"type": "leaderboard"})

    # ------------------------------------------------------------------ public views
    def session_view(self, session_id: str) -> dict[str, Any] | None:
        st = self.settings()
        with self.db.session() as s:
            gs = s.get(GameSession, session_id)
            if gs is None:
                return None
            p = gs.player
            left, allowed = players.attempts_left(s, p, st.max_attempts)
            entry = leaderboard.rank_of(s, p.id) if p.deleted_at is None else None
            result = gs.result_json or {}
            score = result.get("score") or {}
            return {
                "session_id": gs.id,
                "status": gs.status,
                "display_name": display_name(p.name),
                "attempt": gs.attempt_no,
                "max_attempts": allowed,
                "attempts_left": left,
                "end_reason": gs.end_reason,
                "elapsed_s": gs.elapsed_s,
                "overtime_s": gs.overtime_s,
                "clock": result.get("clock"),
                "sensor_connected": gs.sensor_connected,
                "score_total": num(gs.score_total) if gs.status == FINISHED else None,
                "score_available": num(gs.score_available) if gs.status == FINISHED else None,
                "categories": score.get("categories", []) if gs.status == FINISHED else [],
                "counts": result.get("counts") if gs.status == FINISHED else None,
                "rank": entry.rank if entry else None,
                "best_score": num(entry.best_score) if entry else None,
            }

    def _player_summary(self, s: Session, p: Player, st: app_settings.EventSettings) -> dict[str, Any]:
        """Every played attempt of a player plus their best score (same rule as the leaderboard)."""
        left, allowed = players.attempts_left(s, p, st.max_attempts)
        played = s.execute(
            select(GameSession)
            .where(GameSession.player_id == p.id, GameSession.status == FINISHED)
            .order_by(GameSession.attempt_no)
        ).scalars().all()
        entry = leaderboard.rank_of(s, p.id) if p.deleted_at is None else None
        best_attempt = next((gs.attempt_no for gs in played if entry and gs.id == entry.session_id), None)
        # Raffle entries exactly as the draw counts them (best score of the FINISHED games; deleted: none).
        scores = [gs.score_total for gs in played if gs.score_total is not None]
        entries = raffle.entries_for(max(scores) if scores else None) if played and p.deleted_at is None else 0
        return {
            "attempts": [
                {
                    "attempt": gs.attempt_no,
                    "score_total": num(gs.score_total),
                    "score_available": num(gs.score_available),
                    "elapsed_s": gs.elapsed_s,
                    "end_reason": gs.end_reason,
                }
                for gs in played
            ],
            "best_score": num(entry.best_score) if entry else None,
            "best_attempt": best_attempt,
            "rank": entry.rank if entry else None,
            "attempts_left": left,
            "max_attempts": allowed,
            "raffle_entries": entries,
        }

    def session_summary(self, session_id: str) -> dict[str, Any] | None:
        """All attempts of the player of this session (kiosk popup after the last result / Done)."""
        st = self.settings()
        with self.db.session() as s:
            gs = s.get(GameSession, session_id)
            if gs is None:
                return None
            return {"display_name": display_name(gs.player.name), **self._player_summary(s, gs.player, st)}

    def phone_results(self, phone_raw: str) -> dict[str, Any]:
        """A returning player's attempts by phone. Like /players/check, never returns the name."""
        st = self.settings()
        try:
            phone = normalize_phone(phone_raw, st.default_phone_region)
        except InvalidPhone:
            raise ApiError("INVALID_PHONE")
        with self.db.session() as s:
            p = players.get_by_phone(s, phone)
            if p is None:
                return {"attempts": [], "best_score": None, "best_attempt": None, "rank": None,
                        "attempts_left": st.max_attempts, "max_attempts": st.max_attempts, "raffle_entries": 0}
            return self._player_summary(s, p, st)

    def current(self, s: Session, device_id: str) -> dict[str, Any] | None:
        rt = self.hub.devices.get(device_id)
        status = (rt.status if rt else None) or {}
        online = self.hub.is_online(device_id)
        active = self._active_session(s, device_id)
        if active is None and not (online and status.get("state") in GAME_STATES):
            return None
        same = active is not None and status.get("session_id") == active.id
        live = status if (same or active is None) and online else {}
        out = {
            "session_id": active.id if active else None,
            "driver": display_name(active.player.name) if active else None,
            "attempt": active.attempt_no if active else None,
            "max_attempts": players.attempts_allowed(active.player, app_settings.load(s).max_attempts) if active else None,
            "status": active.status if active else None,
            "state": live.get("state") or (active.status if active else None),
            "clock": live.get("clock"),
            "elapsed_s": live.get("elapsed_s"),
            "countdown_left": live.get("countdown_left"),
            "live_score": live.get("live_score"),
            "events": live.get("events"),
            "sensor_connected": live.get("sensor_connected"),
        }
        return out

    def kiosk_state(self) -> dict[str, Any]:
        device_id = self.config.track_device_id
        with self.db.session() as s:
            st = app_settings.load(s)
            cur = self.current(s, device_id)
        online = self.hub.is_online(device_id)
        return {
            "device_online": online,
            "busy": cur is not None,
            "kiosk_open": st.kiosk_open,
            "event_name": st.event_name,
            "countdown_s": st.countdown_s,
            "max_attempts": st.max_attempts,
            "result_screen_s": st.result_screen_s,
            "leaderboard_size": st.leaderboard_size,
            "default_phone_region": st.default_phone_region,
            "current": cur,
        }

    # ------------------------------------------------------------------ broadcasting
    def _status_messages(self, device_id: str, payload: dict[str, Any], info: dict[str, Any]):
        mine = info.get("session_id") is not None and payload.get("session_id") == info.get("session_id")
        public = {
            "type": "status",
            "device_id": device_id,
            "online": True,
            "busy": bool(info.get("session_id")) or payload.get("state") in GAME_STATES,
            "session_id": payload.get("session_id"),
            "state": payload.get("state"),
            "countdown_left": payload.get("countdown_left"),
            "clock": payload.get("clock"),
            "elapsed_s": payload.get("elapsed_s"),
            "live_score": payload.get("live_score"),
            "events": payload.get("events"),
            "sensor_connected": payload.get("sensor_connected"),
            "driver": info.get("driver"),
            "attempt": info.get("attempt") if mine else None,
            "max_attempts": info.get("allowed") if mine else None,
            "active_session_id": info.get("session_id"),
        }
        admin = {**public, "camera_ok": payload.get("camera_ok"), "name": info.get("name"),
                 "player_id": info.get("player_id"), "sent_at": payload.get("sent_at")}
        return public, admin

    def _broadcast_session_event(self, event: str, data: dict[str, Any]) -> None:
        public = {"type": "session", "event": event, "session_id": data["session_id"], "driver": data.get("driver"),
                  "attempt": data.get("attempt"), "max_attempts": data.get("allowed")}
        if data.get("previous_session_id"):
            # Started from the track's START button: the kiosk hands over from this result screen.
            public["previous_session_id"] = data["previous_session_id"]
        admin ={**public, "name": data.get("name"), "player_id": data.get("player_id"), "reason": data.get("reason")}
        self.hub.broadcast(public, admin)

    def _broadcast_device(self, device_id: str) -> None:
        online = self.hub.is_online(device_id)
        self.hub.broadcast({"type": "device", "device_id": device_id, "online": online})

    # ------------------------------------------------------------------ lifecycle
    def recover_on_startup(self) -> None:
        """PENDING sessions can't be acked any more (their waiter died with the process)."""
        now = utcnow()
        with self.db.session() as s:
            res = s.execute(
                update(GameSession).where(GameSession.status == PENDING)
                .values(status=FAILED, ended_at=now, end_reason="server_restart")
            )
            s.execute(
                update(DeviceCommand)
                .where(DeviceCommand.delivered_at.is_(None), DeviceCommand.cancelled_at.is_(None))
                .values(cancelled_at=now)
            )
            if res.rowcount:
                log.warning("marked %d PENDING session(s) FAILED after restart", res.rowcount)
            for ds in s.execute(select(DeviceState)).scalars():
                rt = self.hub.device(ds.device_id)
                rt.status = ds.status_json
                rt.last_status_at = ds.last_status_at

    async def monitor_loop(self) -> None:
        """Broadcast device online/offline transitions."""
        while True:
            try:
                for device_id, rt in list(self.hub.devices.items()):
                    online = self.hub.is_online(device_id)
                    if online != rt.online:
                        rt.online = online
                        log.info("device %s is %s", device_id, "online" if online else "OFFLINE")
                        self._broadcast_device(device_id)
                        self.hub.broadcast({"type": "kiosk"})
            except Exception:  # never let the monitor die
                log.exception("monitor loop error")
            await asyncio.sleep(self.config.monitor_interval_s)
