"""Event settings editable by admins (stored in the `settings` table)."""
from __future__ import annotations

from typing import Any

import phonenumbers
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AppSetting


class EventSettings(BaseModel):
    max_attempts: int = Field(3, ge=1, le=50)
    countdown_s: int = Field(6, ge=1, le=30)
    event_name: str = Field("Driver Behaviour Test", min_length=1, max_length=80)
    default_phone_region: str = Field("AE", min_length=2, max_length=2)
    leaderboard_size: int = Field(10, ge=1, le=100)
    kiosk_open: bool = True
    result_screen_s: int = Field(20, ge=5, le=300)

    @field_validator("default_phone_region")
    @classmethod
    def _region(cls, v: str) -> str:
        v = v.upper()
        if v not in phonenumbers.SUPPORTED_REGIONS:
            raise ValueError("unknown region code")
        return v


class EventSettingsPatch(BaseModel):
    max_attempts: int | None = Field(None, ge=1, le=50)
    countdown_s: int | None = Field(None, ge=1, le=30)
    event_name: str | None = Field(None, min_length=1, max_length=80)
    default_phone_region: str | None = Field(None, min_length=2, max_length=2)
    leaderboard_size: int | None = Field(None, ge=1, le=100)
    kiosk_open: bool | None = None
    result_screen_s: int | None = Field(None, ge=5, le=300)


def load(db: Session) -> EventSettings:
    rows = db.execute(select(AppSetting)).scalars().all()
    data: dict[str, Any] = {r.key: r.value_json for r in rows if r.key in EventSettings.model_fields}
    return EventSettings(**data)


def ensure_defaults(db: Session) -> None:
    existing = {r.key for r in db.execute(select(AppSetting)).scalars().all()}
    for key, value in EventSettings().model_dump().items():
        if key not in existing:
            db.add(AppSetting(key=key, value_json=value))


def apply_patch(db: Session, patch: EventSettingsPatch) -> tuple[EventSettings, dict[str, tuple[Any, Any]]]:
    """Validate the merged result, persist changed keys, return (new, {key: (old, new)})."""
    current = load(db)
    changes = patch.model_dump(exclude_unset=True, exclude_none=True)
    merged = EventSettings(**{**current.model_dump(), **changes})
    diff: dict[str, tuple[Any, Any]] = {}
    for key, new in merged.model_dump().items():
        old = getattr(current, key)
        if old != new:
            diff[key] = (old, new)
            row = db.get(AppSetting, key)
            if row is None:
                db.add(AppSetting(key=key, value_json=new))
            else:
                row.value_json = new
    return merged, diff
