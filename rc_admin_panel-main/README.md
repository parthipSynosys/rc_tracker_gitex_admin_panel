# driver-test-web

Kiosk, backend and admin panel for the RC-car **Driver Behaviour Test**.

- **Kiosk** (`/`, tablet): opens on the registration form → countdown → live timer (same `MM:SS.mmm` countdown as
  the track screen) → result → back to an empty form.
- **Admin** (`/admin`): live track health, players, sessions, leaderboard, **raffle draw**, settings, CSV export,
  audit log, staff accounts.
- **Backend** (FastAPI): enforces the attempt limit, runs one game at a time, talks to the track PC
  (`monitor.py`) over the [device contract](docs/DEVICE_CONTRACT.md), and **stores exactly the score the
  device sends**. It never computes or changes a score.

```
tablet (kiosk)  ──HTTP/WS──►  backend :8000  ◄──long-poll / ack / status / results──  track PC (monitor.py)
admin laptop    ──HTTP/WS──►     │ SQLite (or Postgres)
```

To put it on the internet (VPS + HTTPS), see **[HOSTING.md](HOSTING.md)**.

## Windows setup (event LAN)

Requirements: **Python 3.11+** (tested on 3.14) and **Node.js 20+** (tested on 24; only needed to build the frontend).

```powershell
cd driver-test-web
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # venv + pip install, npm install + build, creates .env
notepad .env                                                 # set DEVICE_KEY, JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD
scripts\run-backend.cmd                                      # http://0.0.0.0:8000
```

Manual equivalent:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
cd ..\frontend
npm install
npm run build                      # FastAPI serves frontend\dist
cd ..\backend
python -m uvicorn app.asgi:app --host 0.0.0.0 --port 8000 --workers 1
```

- **Always run one worker** (`--workers 1`). Long-poll waiters, ack waiters, the per-track lock and
  WebSocket clients live in memory.
- The database schema is created/upgraded automatically at startup (Alembic `upgrade head`, disable with
  `AUTO_MIGRATE=false`). Manual: `cd backend && .venv\Scripts\alembic upgrade head`.
- The first admin is created from `ADMIN_EMAIL` / `ADMIN_PASSWORD` if no admin exists yet. Add operators
  in **Admin → Staff**.
- Allow the port through the Windows firewall (admin PowerShell):
  `netsh advfirewall firewall add rule name="Driver Test 8000" dir=in action=allow protocol=TCP localport=8000`
- Tablet: open `http://<server-ip>:8000/` in a full-screen/kiosk browser. Admin: `http://<server-ip>:8000/admin`.

### Development (hot reload)

```powershell
# terminal 1
cd backend; .venv\Scripts\activate; python -m uvicorn app.asgi:app --reload --port 8000
# terminal 2  (proxies /api and /ws to :8000)
cd frontend; npm run dev          # http://localhost:5173  and  /admin
# terminal 3  (fake track)
scripts\run-simulator.cmd
```

## Device simulator (demo without the track)

`backend/tools/device_simulator.py` behaves like `monitor.py` over the contract (stdlib only): long-poll,
ack, status heartbeats through COUNTDOWN → RUNNING → FINISHED, random driving events, and a result with
plausible scores (retried until 2xx, like the real outbox). It reads the key from `--key`,
`TRACKER_DEVICE_KEY`, `DEVICE_KEY`, or `.env`.

```powershell
scripts\run-simulator.cmd                       # normal 25-40 s games
scripts\run-simulator.cmd --game-s 5 8          # short games
scripts\run-simulator.cmd --no-sensor           # no MPU-6050: live score "--", total null (never ranks)
scripts\run-simulator.cmd --reject busy         # every start is rejected -> kiosk shows DEVICE_REJECTED
scripts\run-simulator.cmd --no-ack              # never acks -> backend gives up after 5 s, attempt not used
scripts\run-simulator.cmd --url http://192.168.1.10:8000
```

## Connecting the real track (monitor.py)

On the track PC, in `config.py` of the tracker:

```python
BACKEND_ENABLED = True
BACKEND_URL = "http://<server-ip>:8000"   # this backend
DEVICE_ID = "track-1"                     # must match TRACK_DEVICE_ID here (default track-1)
```

and set the device key as an environment variable with **the same value as `DEVICE_KEY`** in this app's `.env`:

```powershell
setx TRACKER_DEVICE_KEY "the-same-value-as-DEVICE_KEY"    # then open a NEW terminal
python monitor.py
```

Admin → Live shows the track as **Online** once status heartbeats arrive (online = a status in the last 6 s).
If the key is wrong, every device call gets `401` and the backend log says so.

## How a game flows

1. Kiosk `POST /api/sessions` validates the name, phone (E.164, default region from settings) and consent,
   and checks the kiosk is open, the player has chances left, the track is online and free.
2. In one DB transaction (under a per-track `asyncio.Lock`, backed by partial unique indexes) it creates the
   player if new, a `PENDING` session and a `start_session` command, then wakes the device's long-poll.
3. The device acks. `accepted:true` within 5 s → `COUNTDOWN`, the attempt is used, kiosk gets `201`.
   Rejected or no ack → `FAILED`, the attempt is **not** used, kiosk gets `503`.
4. Status heartbeats drive the kiosk countdown correction and live screen (`/ws/live`).
5. The result is stored verbatim. Repeats return `{"duplicate": true}` and change nothing.

Leaderboard: best per player = highest `score.total`; ties → lower `elapsed_s`, then earlier `ended_at`.
`total = null` never ranks. Public views show `Aisha K.` and `+971 •• ••• 4567` only.

## Raffle draw (Admin → Raffle draw)

Entries come from each player's **best** score over their attempts: below 50 → 1 entry, 50-89 → 2, 90 or more → 3.
A player who played but got no score (e.g. sensor off) gets 1 entry; players who never played (only failed
starts) and deleted players are not in the draw. "Draw winner" picks one entry at random on the server
(`secrets.SystemRandom`), excludes earlier winners by default, and records every draw in the audit log.

## API

Interactive docs: `http://<server>:8000/api/docs`.

| Area | Endpoints |
|---|---|
| Kiosk | `GET /api/kiosk/state` · `POST /api/players/check` · `POST /api/players/results` · `POST /api/sessions` · `GET /api/sessions/{id}` · `GET /api/sessions/{id}/summary` · `POST /api/sessions/{id}/end` (Play again in overtime) · `GET /api/leaderboard?limit=10` · `WS /ws/live` |
| Device | `GET /api/device/commands` · `POST /api/device/ack` · `POST /api/device/status` · `POST /api/device/results` (header `X-Device-Key`) |
| Admin (JWT) | `POST /api/admin/login` · `GET /overview` · `POST /kiosk` · `POST /sessions/{id}/close` · `GET/PATCH/DELETE /players[/{id}]` · `POST /players/{id}/grant-attempt` · `GET /sessions[/{id}]` · `GET /leaderboard` · `GET/PUT /settings` · `GET /export/players.csv` · `GET /export/sessions.csv` · `GET /audit` · `GET/POST/PATCH /users` · `WS /ws/admin?token=` |

Kiosk errors are `{code, message}`: `INVALID_NAME`, `INVALID_PHONE`, `CONSENT_REQUIRED` (422),
`NO_ATTEMPTS_LEFT` (403), `TRACK_BUSY` (409), `KIOSK_CLOSED` (423), `DEVICE_OFFLINE` / `DEVICE_REJECTED` (503),
`RATE_LIMITED` (429).

Roles: **operator** runs the event (live view, open/close kiosk, players & sessions with masked phones, edit
name, grant +1 attempt, close a stuck session). **admin** can also change settings, delete players, export
CSVs, read the audit log and manage staff, and sees full phone numbers.

## Tests

```powershell
cd backend;  .venv\Scripts\python -m pytest -q           # 44 tests
cd frontend; npm test                                    # Vitest: countdown + register form
cd frontend; npm run build; npx playwright install chromium; npm run e2e   # kiosk flow vs. real backend + simulator
```

## Assumptions

Decisions the spec left open, and how this app resolves them:

1. **Returning player, different name:** identity is the phone number. The name stored at first registration
   is kept; staff can edit it. `/api/players/check` never returns the name.
2. **When an attempt is "used":** a `PENDING` session reserves the attempt while the backend waits for the ack
   (so two parallel submits for one phone can't both pass). It is released if the session ends `FAILED`.
3. **Ack timeout maps to `DEVICE_OFFLINE`** (503, `reason: "ack_timeout"`); an explicit rejection maps to
   `DEVICE_REJECTED` (503, `reason` from the device).
4. **Late ack / late result for a `FAILED` session:** a late ack gets `409` and is logged. A result for a
   `FAILED` session is kept in `result_json` for staff but does not count or rank (the kiosk already told the
   player nothing was played). A pending command is cancelled at timeout so it can't be delivered later.
5. **Stuck sessions:** if the track reports IDLE (or a different session) for 20 s after the countdown
   should have ended (e.g. the operator cancelled the countdown with `g`, or the track restarted), the
   session is closed as `abandoned` without a score. Staff can also close it from Admin → Live. In both
   cases the attempt stays used (no refunds, as specified), and a result that still arrives later is stored as sent.
6. **Local games** (started with `g` on the track, no session) make the track "busy" for the kiosk while the
   device reports COUNTDOWN/RUNNING/OVERTIME; they are not stored.
7. **Unknown `session_id`:** status → `200` (heartbeat still counts); result → `200 {"ignored": true}` so the
   device outbox drains instead of retrying forever; ack → `409`. Never `500`.
8. **`score_total` is stored as a float**, so a non-integer total is kept exactly; APIs show `82`, not `82.0`.
9. **Delete player = anonymise:** name → "Deleted player", phone and consent removed, command payloads scrubbed,
   audit log entries hold no personal data. Scores stay as anonymous statistics and leave the leaderboard. The
   same phone may register again with fresh chances.
10. **Phones / names (relaxed):** no strict validation. Any phone with 4-15 digits is accepted; real numbers are
    normalised to E.164 so "050 123 4567" and "+971501234567" are the same player, anything else is stored as its
    digits. Names are any text of 1-40 characters. Operators see masked numbers in admin; admins see full numbers.
11. **"Today"** in the admin overview uses the server's local time zone.
12. **Rate limits** (per client IP, in memory): 30 checks/min, 10 session submits/min, 10 admin logins/min.
    All kiosk traffic comes from one tablet, so these are generous for one kiosk.
13. **Admin token** is kept in `sessionStorage` (staff data only); the kiosk stores nothing in the browser.
14. **Single track** (`TRACK_DEVICE_ID`, default `track-1`). Data model and locks are per device, so more tracks
    would mostly need a kiosk ↔ track mapping.
15. **Changing `max_attempts`** applies to everyone immediately; nothing stored is changed.
