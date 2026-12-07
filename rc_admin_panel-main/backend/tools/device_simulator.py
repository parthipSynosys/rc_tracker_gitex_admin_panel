#!/usr/bin/env python
"""Device simulator: behaves like monitor.py over the device API contract.

Stdlib only. Long-polls for commands, acks within ~0.1 s, runs the countdown, a game with
random driving events, then posts the result (retried until 2xx, like monitor.py's outbox).

    python tools/device_simulator.py                      # normal
    python tools/device_simulator.py --reject busy        # every start_session is rejected
    python tools/device_simulator.py --no-sensor          # no MPU-6050: live_score/total = null
    python tools/device_simulator.py --no-ack             # never ack (backend times out after 5 s)
    python tools/device_simulator.py --game-s 4 6         # short games (demos / e2e tests)
    python tools/device_simulator.py --auto-start 8       # press START 8 s after each saved game

Press Enter in this window to press the track's START button: the simulator asks the backend
(POST /api/device/start_request) to give the track to the player on the kiosk result screen, and
runs a local, unsaved game (session_id null) when nobody is waiting - like monitor.py.

Key: --key, or env TRACKER_DEVICE_KEY, or env DEVICE_KEY (also read from ../.env).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import queue
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

CATEGORY_AVAILABLE = {"braking": 35, "acceleration": 25, "cornering": 25, "time": 15}
CATEGORY_NAMES = {"braking": "Braking", "acceleration": "Acceleration", "cornering": "Cornering", "time": "Time"}
PENALTY = {
    ("BRAKE", "MEDIUM"): 4, ("BRAKE", "HARD"): 8,
    ("ACCEL", "MEDIUM"): 3, ("ACCEL", "HARD"): 6,
    ("CORNER", "MEDIUM"): 3, ("CORNER", "HARD"): 7,
}
CAT_OF = {"BRAKE": "braking", "ACCEL": "acceleration", "CORNER": "cornering"}
TIME_LIMIT_S = 30.0  # like monitor.py GAME_TIME_S: countdown, then OVERTIME counts on
TARGET_S = 30.0
LOCAL_COUNTDOWN_S = 3  # countdown of a game started with START when nobody is waiting


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def clock(elapsed: float) -> str:
    """Same as monitor.py GameTimer.clock: remaining time rounded up ('0:30'), '-0:04' in overtime."""
    r = TIME_LIMIT_S - elapsed
    if r > 0:
        s = math.ceil(r - 1e-9)
        return f"{s // 60}:{s % 60:02d}"
    o = int(math.floor(-r + 1e-9))
    return f"-{o // 60}:{o % 60:02d}" if o >= 1 else "0:00"


def load_env_key() -> str | None:
    for var in ("TRACKER_DEVICE_KEY", "DEVICE_KEY"):
        if os.environ.get(var):
            return os.environ[var]
    for env in (Path(__file__).resolve().parents[2] / ".env", Path(__file__).resolve().parents[1] / ".env"):
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("DEVICE_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


class Http:
    def __init__(self, base: str, key: str):
        self.base = base.rstrip("/")
        self.key = key

    def request(self, method: str, path: str, body: dict | None = None, timeout: float = 10.0):
        data = json.dumps(body, allow_nan=False).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("X-Device-Key", self.key)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw) if raw else None
            except ValueError:
                return e.code, None


class Simulator:
    def __init__(self, args):
        self.a = args
        self.http = Http(args.url, args.key)
        self.commands: queue.Queue[dict] = queue.Queue()
        self.presses: queue.Queue[str] = queue.Queue()  # "start" (button) / "local" (backend said no)
        self.auto_start_at: float | None = None
        self.outbox: queue.Queue[tuple[str, str, dict]] = queue.Queue()
        self.stop = threading.Event()
        self.rng = random.Random(args.seed)
        self.state = "IDLE"
        self.session: dict | None = None
        self.countdown_until = 0.0
        self.game_start = 0.0
        self.game_len = 0.0
        self.finished_until = 0.0
        self.events: list[dict] = []
        self.counts = self._zero_counts()
        self.game_number = 0
        self.started_at = ""
        self.next_event_at = 0.0

    @staticmethod
    def _zero_counts():
        return {"BRAKE": {"NORMAL": 0, "MEDIUM": 0, "HARD": 0},
                "ACCEL": {"NORMAL": 0, "MEDIUM": 0, "HARD": 0},
                "CORNER": {"MEDIUM": 0, "HARD": 0}}

    def log(self, *msg):
        print(time.strftime("%H:%M:%S"), *msg, flush=True)

    # ---------------------------------------------------------------- threads
    def poller(self):
        backoff = 1.0
        while not self.stop.is_set():
            try:
                code, body = self.http.request(
                    "GET", f"/api/device/commands?device_id={self.a.device_id}&wait=20", timeout=35
                )
                if code == 200 and body and body.get("command"):
                    self.commands.put(body["command"])
                elif code == 401:
                    self.log("!! 401 from backend - check DEVICE_KEY / TRACKER_DEVICE_KEY")
                    time.sleep(5)
                elif code not in (200, 204):
                    raise RuntimeError(f"HTTP {code}")
                backoff = 1.0
            except Exception as e:  # noqa: BLE001
                self.log(f"poll error: {e} (retry in {backoff:.0f}s)")
                time.sleep(backoff)
                backoff = min(30.0, backoff * 2)

    def send_ack(self, body: dict):
        """Acks are time-critical (backend waits max 5 s): own thread, never queued behind results."""
        def _go():
            try:
                code, resp = self.http.request("POST", "/api/device/ack", body, timeout=4)
                if code != 200:
                    self.log(f"ack -> HTTP {code} {resp}")
            except Exception as e:  # noqa: BLE001
                self.log(f"ack error: {e}")
        threading.Thread(target=_go, daemon=True).start()

    def sender(self):
        """Result outbox: retried with backoff until a 2xx (incl. {"duplicate": true})."""
        while not self.stop.is_set():
            try:
                kind, path, body = self.outbox.get(timeout=0.5)
            except queue.Empty:
                continue
            backoff = 1.0
            while not self.stop.is_set():
                try:
                    code, resp = self.http.request("POST", path, body)
                    if 200 <= code < 300:
                        self.log(f"result delivered: {resp}")
                        break
                    self.log(f"{kind} -> HTTP {code} {resp}; retrying")
                except Exception as e:  # noqa: BLE001
                    self.log(f"{kind} error: {e}; retry in {backoff:.0f}s")
                time.sleep(backoff)
                backoff = min(30.0, backoff * 2)

    def status_sender(self, holder: dict):
        """Always sends the newest status (stale ones are dropped)."""
        while not self.stop.is_set():
            body = holder.pop("next", None)
            if body is None:
                time.sleep(0.05)
                continue
            try:
                self.http.request("POST", "/api/device/status", body, timeout=5)
            except Exception as e:  # noqa: BLE001
                self.log(f"status error: {e}")
                time.sleep(1)

    def keyboard(self):
        """Enter = START button."""
        for _ in sys.stdin:
            self.presses.put("start")

    def send_start_request(self):
        """START pressed: hand the track to the waiting kiosk player, else fall back to a local game."""
        def _go():
            try:
                code, resp = self.http.request(
                    "POST", "/api/device/start_request", {"device_id": self.a.device_id}, timeout=4
                )
            except Exception as e:  # noqa: BLE001
                code, resp = 0, {"error": str(e)}
            if code == 200 and resp and resp.get("queued"):
                self.log(f">> START: queued {resp['session_id']} - waiting for start_session")
                return
            self.log(f">> START: not queued ({(resp or {}).get('reason') or f'HTTP {code}'}) - local game")
            self.presses.put("local")
        threading.Thread(target=_go, daemon=True).start()

    def handle_press(self, press: str):
        if self.busy():
            self.log(f"   START ignored: track busy ({self.state})")
            return
        if press == "start":
            self.send_start_request()
        else:  # local, unsaved game: like monitor.py when the button is pressed without a session
            self.state = "COUNTDOWN"
            self.countdown_until = time.monotonic() + LOCAL_COUNTDOWN_S
            self.log("local game (not saved)")

    # ---------------------------------------------------------------- game logic
    def busy(self) -> bool:
        return self.state in ("COUNTDOWN", "RUNNING", "OVERTIME") or self.session is not None

    def handle_command(self, cmd: dict):
        if cmd.get("type") == "end_session":  # kiosk Play again in overtime: end this game now
            if self.session and self.session.get("session_id") == cmd.get("session_id") and self.state == "RUNNING":
                self.log("<< end_session (Play again on the kiosk)")
                self.end_game("button")
            else:
                self.log(f"<< end_session for {cmd.get('session_id')} ignored - not the running game")
            return
        if cmd.get("type") != "start_session":
            self.log(f"unknown command {cmd}")
            return
        sid = cmd["session_id"]
        self.log(f"<< start_session {cmd.get('player_name')} attempt {cmd.get('attempt')}/{cmd.get('max_attempts')}")
        if self.a.no_ack:
            self.log("   (--no-ack: ignoring)")
            return
        if self.a.reject or self.busy():
            reason = self.a.reject or "busy"
            self.send_ack({"device_id": self.a.device_id, "session_id": sid, "accepted": False, "reason": reason})
            self.log(f">> ack accepted:false reason {reason}")
            return
        self.session = cmd
        self.state = "COUNTDOWN"
        self.countdown_until = time.monotonic() + float(cmd.get("countdown_s", 6))
        self.send_ack({"device_id": self.a.device_id, "session_id": sid, "accepted": True})
        self.log(">> ack accepted:true")

    def start_game(self):
        self.state = "RUNNING"
        self.game_number += 1
        self.game_start = time.monotonic()
        lo, hi = self.a.game_s
        self.game_len = self.rng.uniform(lo, hi)
        self.events = []
        self.counts = self._zero_counts()
        self.started_at = now_iso()
        self.next_event_at = self.game_start + self.rng.uniform(0.8, 3.0)
        self.log(f"GO! game #{self.game_number} ({self.game_len:.1f}s)")

    def maybe_event(self, t: float):
        if self.a.no_sensor or t < self.next_event_at:
            return
        self.next_event_at = t + self.rng.uniform(1.0, 4.0) * (self.a.game_s[1] / 35.0 + 0.3)
        typ = self.rng.choice(["BRAKE", "ACCEL", "CORNER", "CORNER"])
        levels = ["MEDIUM", "HARD"] if typ == "CORNER" else ["NORMAL", "NORMAL", "MEDIUM", "HARD"]
        lvl = self.rng.choice(levels)
        self.counts[typ][lvl] += 1
        ev = {
            "time": datetime.now().strftime("%H:%M:%S.") + str(datetime.now().microsecond // 100000),
            "type": typ, "level": lvl,
            "peak_cms2": round(self.rng.uniform(60, 180), 1),
            "duration_s": round(self.rng.uniform(0.3, 1.5), 1),
            "direction": self.rng.choice(["L", "R"]) if typ == "CORNER" else None,
            "turn_deg": round(self.rng.uniform(30, 110), 1) if typ == "CORNER" else None,
        }
        self.events.append(ev)
        self.log(f"   event {typ} {lvl}")

    def lost(self, cat: str) -> int:
        typ = {v: k for k, v in CAT_OF.items()}[cat]
        return sum(PENALTY.get((typ, lvl), 0) * n for lvl, n in self.counts[typ].items())

    def live_score(self, elapsed: float):
        if self.a.no_sensor:
            return None
        total = 100
        for cat in ("braking", "acceleration", "cornering"):
            total -= min(CATEGORY_AVAILABLE[cat], self.lost(cat))
        return total

    def build_score(self, elapsed: float) -> dict:
        time_lost = min(15, int(max(0.0, elapsed - TARGET_S) / 2))
        time_cat = {"key": "time", "name": "Time", "kept": 15 - time_lost, "available": 15, "lost": time_lost,
                    "detail": f"{elapsed:.1f} s"}
        if self.a.no_sensor:
            return {"total": None, "available": 15, "categories": [time_cat]}
        cats = []
        for cat in ("braking", "acceleration", "cornering"):
            avail = CATEGORY_AVAILABLE[cat]
            lost = min(avail, self.lost(cat))
            typ = {v: k for k, v in CAT_OF.items()}[cat]
            parts = [f"{n} {lvl.lower()}" for lvl, n in self.counts[typ].items() if n and lvl != "NORMAL"]
            cats.append({"key": cat, "name": CATEGORY_NAMES[cat], "kept": avail - lost, "available": avail,
                         "lost": lost, "detail": ", ".join(parts) or "clean"})
        cats.append(time_cat)
        return {"total": sum(c["kept"] for c in cats), "available": 100, "categories": cats}

    def end_game(self, reason: str | None = None):
        elapsed = time.monotonic() - self.game_start
        sid = self.session["session_id"] if self.session else None
        result = {
            "device_id": self.a.device_id,
            "session_id": sid,
            "game_number": self.game_number,
            "started_at": self.started_at,
            "ended_at": now_iso(),
            "end_reason": reason or ("finish" if self.rng.random() < 0.9 else "button"),
            "elapsed_s": round(elapsed, 2),
            "overtime_s": round(max(0.0, elapsed - TIME_LIMIT_S), 2),
            "clock": clock(elapsed),
            "sensor_connected": not self.a.no_sensor,
            "score": self.build_score(elapsed),
            "counts": self.counts,
            "events": self.events,
            "distance_cm": round(self.rng.uniform(250, 400), 1),
        }
        self.state = "FINISHED"
        self.finished_until = time.monotonic() + 3.0
        if sid:
            self.outbox.put(("result", "/api/device/results", result))
            self.log(f"FINISH {result['clock']} score {result['score']['total']}")
            if self.a.auto_start is not None:
                self.auto_start_at = time.monotonic() + self.a.auto_start
        else:
            self.log(f"FINISH local game {result['clock']} (not saved)")
        self.session = None

    def status_body(self) -> dict:
        t = time.monotonic()
        elapsed = (t - self.game_start) if self.state in ("RUNNING", "OVERTIME") else 0.0
        state = self.state
        if state == "RUNNING" and elapsed > TIME_LIMIT_S:
            state = "OVERTIME"
        cnt = {k: sum(v.values()) - v.get("NORMAL", 0) for k, v in self.counts.items()}
        return {
            "device_id": self.a.device_id,
            "session_id": self.session["session_id"] if self.session else None,
            "state": state,
            "countdown_left": max(1, int(self.countdown_until - t + 0.999)) if state == "COUNTDOWN" else None,
            "clock": clock(elapsed),
            "elapsed_s": round(elapsed, 1),
            "live_score": self.live_score(elapsed) if state in ("RUNNING", "OVERTIME") else None,
            "events": cnt if state in ("RUNNING", "OVERTIME", "FINISHED") else {"BRAKE": 0, "ACCEL": 0, "CORNER": 0},
            "sensor_connected": not self.a.no_sensor,
            "camera_ok": True,
            "sent_at": now_iso(),
        }

    def run(self):
        holder: dict = {}
        threads = [self.poller, self.sender, lambda: self.status_sender(holder)]
        if sys.stdin is not None and sys.stdin.isatty():
            threads.append(self.keyboard)
        for target in threads:
            threading.Thread(target=target, daemon=True).start()
        self.log(f"simulator {self.a.device_id} -> {self.a.url}  (Enter = START button, Ctrl+C to stop)")
        next_status = 0.0
        try:
            while True:
                t = time.monotonic()
                while True:
                    try:
                        self.handle_command(self.commands.get_nowait())
                    except queue.Empty:
                        break
                if self.auto_start_at is not None and t >= self.auto_start_at:
                    self.auto_start_at = None
                    self.presses.put("start")
                while True:
                    try:
                        self.handle_press(self.presses.get_nowait())
                    except queue.Empty:
                        break
                if self.state == "COUNTDOWN" and t >= self.countdown_until:
                    self.start_game()
                elif self.state == "RUNNING":
                    self.maybe_event(t)
                    if t - self.game_start >= self.game_len:
                        self.end_game()
                elif self.state == "FINISHED" and t >= self.finished_until:
                    self.state = "IDLE"
                if t >= next_status:
                    holder["next"] = self.status_body()
                    active = self.state in ("COUNTDOWN", "RUNNING", "OVERTIME")
                    next_status = t + (0.5 if active else 2.0)
                time.sleep(0.05)
        except KeyboardInterrupt:
            self.log("stopping")
            self.stop.set()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("BACKEND_URL", "http://127.0.0.1:8000"))
    p.add_argument("--key", default=None, help="device key (default: env TRACKER_DEVICE_KEY / DEVICE_KEY)")
    p.add_argument("--device-id", default="track-1")
    p.add_argument("--reject", metavar="REASON", default=None, help="reject every start_session with this reason")
    p.add_argument("--no-sensor", action="store_true", help="simulate a missing MPU-6050")
    p.add_argument("--no-ack", action="store_true", help="never ack (backend times out)")
    p.add_argument("--game-s", nargs=2, type=float, default=[25.0, 40.0], metavar=("MIN", "MAX"))
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--auto-start", type=float, default=None, metavar="S",
                   help="press START S seconds after each saved game (player on the result screen)")
    a = p.parse_args(argv)
    a.key = a.key or load_env_key()
    if not a.key:
        p.error("no device key: pass --key or set TRACKER_DEVICE_KEY / DEVICE_KEY")
    Simulator(a).run()


if __name__ == "__main__":
    sys.exit(main())
