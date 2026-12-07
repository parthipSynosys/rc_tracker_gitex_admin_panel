"""Device endpoints (contract with monitor.py). Every call needs header X-Device-Key."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from ..context import AppContext, get_ctx
from ..errors import ApiError
from ..schemas.device import AckIn, ResultIn, StartRequestIn, StatusIn
from ..security import device_key_ok

log = logging.getLogger("app.device")


def require_device_key(
    ctx: AppContext = Depends(get_ctx), x_device_key: str | None = Header(default=None)
) -> None:
    if not device_key_ok(ctx.config.device_key, x_device_key):
        raise ApiError("UNAUTHORIZED", "Missing or invalid X-Device-Key.")


router = APIRouter(prefix="/api/device", tags=["device"], dependencies=[Depends(require_device_key)])


@router.get("/commands")
async def commands(
    request: Request,
    device_id: str = Query(..., min_length=1, max_length=64),
    wait: float = Query(20, ge=0, le=60),
    ctx: AppContext = Depends(get_ctx),
):
    cmd = await ctx.game.next_command(device_id, wait, request.is_disconnected)
    if cmd is None:
        return Response(status_code=204)
    return {"command": cmd}


@router.post("/ack")
async def ack(body: AckIn, ctx: AppContext = Depends(get_ctx)):
    code, payload = ctx.game.handle_ack(body)
    return JSONResponse(payload, status_code=code)


@router.post("/start_request")
async def start_request(body: StartRequestIn, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    """START pressed on the track: 200 {"queued":true,"session_id"} or {"queued":false,"reason"}."""
    return await ctx.game.start_request(body.device_id)


@router.post("/status")
async def status(body: StatusIn, ctx: AppContext = Depends(get_ctx)) -> dict[str, Any]:
    return await ctx.game.handle_status(body)


@router.post("/results")
async def results(request: Request, ctx: AppContext = Depends(get_ctx)):
    try:
        raw = await request.json()
    except ValueError:
        return JSONResponse({"code": "VALIDATION_ERROR", "message": "Body must be JSON."}, status_code=422)
    if not isinstance(raw, dict):
        return JSONResponse({"code": "VALIDATION_ERROR", "message": "Body must be an object."}, status_code=422)
    try:
        body = ResultIn.model_validate(raw)
    except ValidationError as e:
        log.warning("invalid result payload: %s", e.errors()[:3])
        return JSONResponse(
            {"code": "VALIDATION_ERROR", "message": "Invalid result payload.",
             "detail": [{"loc": x["loc"], "msg": x["msg"]} for x in e.errors()]},
            status_code=422,
        )
    code, payload, info = await run_in_threadpool(ctx.game.handle_result, body, raw)
    if info is not None:
        ctx.game.after_result(info)
    return JSONResponse(payload, status_code=code)
