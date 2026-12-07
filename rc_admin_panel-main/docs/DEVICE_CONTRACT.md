# Device API contract (track PC ⇄ backend)

Shared with `monitor.py`. **Field names are fixed.** The backend implementation lives in
`backend/app/schemas/device.py` (models) and `backend/app/routers/device.py` (endpoints).

- Header `X-Device-Key: <DEVICE_KEY>` on every call (compared with `hmac.compare_digest`; unset key ⇒ all rejected with 401).
- Times are ISO-8601 with UTC offset. The device only makes outbound calls.

| Call | Request | Response |
|---|---|---|
| `GET /api/device/commands?device_id=track-1&wait=20` | long-poll (server caps at 25 s) | `200 {"command": {...}}` or `204` |
| `POST /api/device/ack` | `{"device_id","session_id","accepted":true}` or `{..., "accepted":false, "reason":"busy"}` | `200 {"ok":true}`; `409` if no kiosk request is waiting (late ack) |
| `POST /api/device/start_request` | `{"device_id":"track-1"}`, sent when START is pressed on the track (see below) | `200 {"queued":true,"session_id":"<uuid>"}` or `200 {"queued":false,"reason":"no_waiting_player\|kiosk_closed\|busy\|no_attempts_left"}`; wrong key ⇒ `401` |
| `POST /api/device/status` | see below | `200 {"ok":true}` (also for unknown `session_id`) |
| `POST /api/device/results` | see below; idempotent on `session_id` | `200 {"ok":true,"duplicate":false}`, repeat ⇒ `200 {"ok":true,"duplicate":true}`, unknown session ⇒ `200 {"ok":false,"ignored":true,"reason":"unknown_session"}`, wrong device ⇒ `409` |

Command:
```json
{"type":"start_session","session_id":"<uuid>","player_name":"Aisha K.","attempt":2,"max_attempts":3,"countdown_s":6}
```
The device acks within 2 s; the backend waits at most 5 s (`ACK_TIMEOUT_S`). A command that was not picked up
before the timeout is cancelled and never delivered later.

Play again in overtime (kiosk button): the backend sends
```json
{"type":"end_session","session_id":"<uuid>","reason":"play_again"}
```
End that game now exactly like the END button and post its result as usual (`end_reason` `button`). No ack. Ignore it
if that session's game is not running any more. It is only sent while the device reports `OVERTIME` for that session,
and dropped if not picked up within 15 s. The kiosk then starts the player's next attempt with a normal `start_session`.

Time limit: the game ends by itself when the overtime reaches `GAME_MAX_OVERTIME_S` (30 s, i.e. `-0:30`), with
`end_reason` `time`.

START button (`start_request`): call it **before** starting a game locally.
- `queued:true`: the player still on the kiosk result screen gets their next attempt. Do **not** start a local game:
  the usual `start_session` command for `session_id` arrives on the long-poll right away; ack it and run it as normal
  (same ack timeout, same countdown, result posted with that `session_id`).
- `queued:false`: nobody is waiting (or the kiosk is closed / track busy / no chances left). Start the local game as
  before (`session_id: null`; it is not saved). If the call fails (network, 5xx), also fall back to a local game.

The backend queues a session only if the kiosk is open, no session is active on the device, the device is not in a
game, and the device's most recent session (FAILED ones are skipped: they never ran) ended `FINISHED` no more than
`result_screen_s` + 10 s ago (server receive time of the result) for a player with chances left, and no other player
has tried to register since. The new session is created exactly like the kiosk's "Play again" (same attempt counting);
its WebSocket `session` events (`pending`, then `countdown` or `failed`) carry `"previous_session_id"` so the kiosk
moves from that result screen to the countdown. Repeated presses get `busy` while that session is active.

Status (every 0.5 s during countdown/game, every 2 s otherwise; device is *online* if a status arrived in the last 6 s):
```json
{"device_id":"track-1","session_id":null,"state":"IDLE|COUNTDOWN|RUNNING|OVERTIME|FINISHED",
 "countdown_left":3,"clock":"0:21","elapsed_s":8.6,"live_score":85,
 "events":{"BRAKE":1,"ACCEL":0,"CORNER":2},"sensor_connected":true,"camera_ok":true,"sent_at":"..."}
```

Result (stored verbatim in `sessions.result_json`; the backend never recomputes a score):
```json
{"device_id":"track-1","session_id":"<uuid>","game_number":7,"started_at":"...","ended_at":"...",
 "end_reason":"finish|button|time","elapsed_s":31.2,"overtime_s":0.0,"clock":"0:31","sensor_connected":true,
 "score":{"total":82,"available":100,"categories":[
   {"key":"braking","name":"Braking","kept":23,"available":35,"lost":12,"detail":"1 hard"},
   {"key":"acceleration", ...}, {"key":"cornering", ...}, {"key":"time", ...}]},
 "counts":{"BRAKE":{"NORMAL":0,"MEDIUM":0,"HARD":1},"ACCEL":{...},"CORNER":{"MEDIUM":0,"HARD":2}},
 "events":[{"time":"14:03:21.4","type":"BRAKE","level":"HARD","peak_cms2":120.0,"duration_s":0.8,
            "direction":null,"turn_deg":null}],
 "distance_cm":312.5}
```

## How the backend maps device messages to session states

| Device message | Session |
|---|---|
| kiosk `POST /api/sessions` | `PENDING` (attempt reserved, command queued, long-poll woken) |
| `start_request` with a player waiting on the result screen | `PENDING` for that player's next attempt (same as kiosk "Play again"); the ack is then handled the same way |
| ack `accepted:true` (≤ 5 s) | `COUNTDOWN`: **the attempt is used** |
| ack `accepted:false` or no ack | `FAILED`: attempt not used, kiosk gets 503 |
| status with this `session_id` and `state` RUNNING/OVERTIME | `RUNNING` |
| result | `FINISHED`, score columns filled from `score.total`, `score.available`, … |
| device reports IDLE / another session for `ABANDON_GRACE_S` (20 s) after the countdown should have ended, or staff press "Close stuck session" | `FINISHED` with `end_reason` `abandoned` / `closed_by_admin`, no score; attempt stays used. A result arriving later is still stored as sent. |
