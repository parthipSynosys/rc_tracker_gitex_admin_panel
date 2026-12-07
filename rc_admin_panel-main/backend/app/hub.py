"""In-memory runtime state. Lives in ONE process: run uvicorn with a single worker.

- per-device asyncio.Event that wakes command long-polls
- per-session futures waiting for the device ack
- per-device asyncio.Lock serialising session creation
- latest device status (also persisted in device_state)
- WebSocket fan-out (public kiosk feed + admin feed)
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("app.hub")


@dataclass
class DeviceRuntime:
    device_id: str
    command_event: asyncio.Event = field(default_factory=asyncio.Event)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_status_mono: float | None = None
    last_status_at: datetime | None = None
    last_poll_at: datetime | None = None
    status: dict[str, Any] | None = None
    online: bool = False
    # When the device was first seen NOT running our active session (for abandonment)
    away_since_mono: float | None = None


@dataclass
class AckResult:
    accepted: bool
    reason: str | None = None


class Client:
    def __init__(self, ws: WebSocket, admin: bool):
        self.ws = ws
        self.admin = admin
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=200)


class Hub:
    def __init__(self, online_window_s: float):
        self.online_window_s = online_window_s
        self.devices: dict[str, DeviceRuntime] = {}
        self.ack_waiters: dict[str, asyncio.Future[AckResult]] = {}
        self.clients: set[Client] = set()

    # ---- devices ---------------------------------------------------------
    def device(self, device_id: str) -> DeviceRuntime:
        d = self.devices.get(device_id)
        if d is None:
            d = self.devices[device_id] = DeviceRuntime(device_id)
        return d

    def is_online(self, device_id: str) -> bool:
        d = self.devices.get(device_id)
        if d is None or d.last_status_mono is None:
            return False
        return (time.monotonic() - d.last_status_mono) <= self.online_window_s

    def wake(self, device_id: str) -> None:
        self.device(device_id).command_event.set()

    # ---- acks ------------------------------------------------------------
    def expect_ack(self, session_id: str) -> asyncio.Future[AckResult]:
        fut: asyncio.Future[AckResult] = asyncio.get_running_loop().create_future()
        self.ack_waiters[session_id] = fut
        return fut

    def drop_ack(self, session_id: str) -> None:
        self.ack_waiters.pop(session_id, None)

    def resolve_ack(self, session_id: str, result: AckResult) -> bool:
        fut = self.ack_waiters.get(session_id)
        if fut is None or fut.done():
            return False
        fut.set_result(result)
        return True

    # ---- websocket fan-out ------------------------------------------------
    def add_client(self, ws: WebSocket, admin: bool) -> Client:
        c = Client(ws, admin)
        self.clients.add(c)
        return c

    def remove_client(self, c: Client) -> None:
        self.clients.discard(c)

    def broadcast(self, message: dict[str, Any], admin_message: dict[str, Any] | None = None) -> None:
        """Send `message` to public clients and `admin_message` (or `message`) to admins."""
        public = json.dumps(message, default=str)
        admin = json.dumps(admin_message, default=str) if admin_message is not None else public
        for c in list(self.clients):
            payload = admin if c.admin else public
            try:
                c.queue.put_nowait(payload)
            except asyncio.QueueFull:
                log.warning("dropping slow websocket client")
                self.clients.discard(c)

    def broadcast_admin(self, message: dict[str, Any]) -> None:
        data = json.dumps(message, default=str)
        for c in list(self.clients):
            if c.admin:
                try:
                    c.queue.put_nowait(data)
                except asyncio.QueueFull:
                    self.clients.discard(c)
