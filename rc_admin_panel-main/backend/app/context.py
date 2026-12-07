from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Request, WebSocket

from .config import Settings
from .db import Database
from .hub import Hub
from .ratelimit import RateLimiter

if TYPE_CHECKING:
    from .services.game import Game


@dataclass
class AppContext:
    config: Settings
    db: Database
    hub: Hub
    game: "Game"
    limiter: RateLimiter
    jwt_secret: str


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_ctx_ws(websocket: WebSocket) -> AppContext:
    return websocket.app.state.ctx
