"""Device API contract (shared with monitor.py; field names are fixed - do not rename).

Inbound models are deliberately lenient (extra fields allowed, most fields optional):
the backend must never lose a result because the device added or omitted a field.
The raw result body is stored verbatim in sessions.result_json.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

DEVICE_STATES = ("IDLE", "COUNTDOWN", "RUNNING", "OVERTIME", "FINISHED")
GAME_STATES = ("COUNTDOWN", "RUNNING", "OVERTIME")


class StartSessionCommand(BaseModel):
    type: Literal["start_session"] = "start_session"
    session_id: str
    player_name: str
    attempt: int
    max_attempts: int
    countdown_s: int


class AckIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    device_id: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=64)
    accepted: bool
    reason: str | None = None


class StartRequestIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    device_id: str = Field(min_length=1, max_length=64)


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    device_id: str = Field(min_length=1, max_length=64)
    session_id: str | None = None
    state: str = "IDLE"
    countdown_left: float | None = None
    clock: str | None = None
    elapsed_s: float | None = None
    live_score: float | None = None
    events: dict[str, int] | None = None
    sensor_connected: bool | None = None
    camera_ok: bool | None = None
    sent_at: datetime | None = None


class Category(BaseModel):
    model_config = ConfigDict(extra="allow")
    key: str
    name: str | None = None
    kept: float | None = None
    available: float | None = None
    lost: float | None = None
    detail: str | None = None


class Score(BaseModel):
    model_config = ConfigDict(extra="allow")
    total: float | None = None
    available: float | None = None
    categories: list[Category] = []


class ResultIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    device_id: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=64)
    game_number: int | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    end_reason: str | None = None
    elapsed_s: float | None = None
    overtime_s: float | None = None
    clock: str | None = None
    sensor_connected: bool | None = None
    score: Score | None = None
    counts: dict[str, dict[str, int]] | None = None
    events: list[dict[str, Any]] | None = None
    distance_cm: float | None = None
