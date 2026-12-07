from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..auth import user_from_token

log = logging.getLogger("app.ws")
router = APIRouter()


async def _serve(ws: WebSocket, admin: bool) -> None:
    ctx = ws.app.state.ctx
    await ws.accept()
    client = ctx.hub.add_client(ws, admin)

    async def sender() -> None:
        while True:
            msg = await client.queue.get()
            await ws.send_text(msg)

    task = asyncio.create_task(sender())
    try:
        snapshot = await run_in_threadpool(ctx.game.kiosk_state)
        await ws.send_text(json.dumps({"type": "hello", "state": snapshot}, default=str))
        while True:
            await ws.receive_text()  # clients may send pings; content is ignored
    except WebSocketDisconnect:
        pass
    except Exception:
        log.debug("websocket closed", exc_info=True)
    finally:
        task.cancel()
        ctx.hub.remove_client(client)


@router.websocket("/ws/live")
async def live(ws: WebSocket) -> None:
    """Public feed for the kiosk: device online/offline, live status, results, leaderboard changes."""
    await _serve(ws, admin=False)


@router.websocket("/ws/admin")
async def admin_feed(ws: WebSocket) -> None:
    """Same feed plus staff-only fields. Auth: ?token=<JWT>."""
    ctx = ws.app.state.ctx
    user = await run_in_threadpool(user_from_token, ctx, ws.query_params.get("token"))
    if user is None:
        await ws.close(code=4401)
        return
    await _serve(ws, admin=True)
