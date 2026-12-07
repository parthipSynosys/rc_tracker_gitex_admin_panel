# Hosting driver-test-web on the internet

This guide puts the kiosk, the admin panel and the backend online at an address like
`https://drivetest.example.com`. The tablet, your phone and the track laptop all connect to that address.

```
tablet (kiosk)   ─┐
admin phone/PC   ─┼──  https://drivetest.example.com  ──  Caddy (HTTPS)  ──  backend :8000  ──  SQLite file
track laptop     ─┘     (monitor.py)
```

**Where to host it:** a small Linux server (a "VPS") from any provider: DigitalOcean, Hetzner, Vultr,
Linode, AWS Lightsail and so on. The smallest plan (1 CPU, 1 GB RAM) is enough.

**Why not Vercel, Netlify or similar "serverless" hosting:** this app has to run as **one program that stays
on all the time**. It keeps the live game, the WebSocket connections and the link to the track in memory,
and it saves data to a file on disk. Serverless hosts start and stop copies of the program on their own, so
the app would break there.

---

## What you need

1. **A VPS running Ubuntu 24.04**, and its IP address (for example `203.0.113.10`).
2. **A domain or subdomain** you control (for example `drivetest.example.com`). It's needed for HTTPS.
3. On your Windows PC: this project folder, and PowerShell (built into Windows).

Throughout this guide, replace:

| Placeholder | With |
|---|---|
| `203.0.113.10` | your server's IP address |
| `drivetest.example.com` | your domain |

---

## Step 1: Point your domain at the server

In your domain provider's DNS settings, add an **A record**:

| Type | Name | Value |
|---|---|---|
| A | `drivetest` (or `@` for the bare domain) | `203.0.113.10` |

It can take from a few minutes to an hour to work. Check from PowerShell:

```powershell
nslookup drivetest.example.com
```

It should show your server's IP.

---

## Step 2: Copy the project to the server

On your **Windows PC**, in PowerShell. This packs the project without the large or secret folders:

```powershell
cd C:\Users\Hp\Desktop\gameWeb
tar -czf driver-test-web.tgz --exclude=node_modules --exclude=.venv --exclude=dist --exclude=data --exclude=__pycache__ --exclude=.env driver-test-web
scp driver-test-web.tgz root@203.0.113.10:/opt/
```

`.env` is left out on purpose. You'll create a fresh one on the server in Step 4.

---

## Step 3: Install what the server needs

Log in to the server:

```powershell
ssh root@203.0.113.10
```

Everything from here on runs **on the server**:

```bash
# System packages: Python, Node.js (only to build the web pages), Caddy (HTTPS)
apt update && apt upgrade -y
apt install -y python3 python3-venv python3-pip curl debian-keyring debian-archive-keyring apt-transport-https ufw
curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
apt install -y nodejs
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | tee /etc/apt/sources.list.d/caddy-stable.list
apt update && apt install -y caddy

# A separate user that runs the app (safer than running it as root)
useradd --system --create-home --shell /usr/sbin/nologin driver

# Unpack the project
cd /opt && tar -xzf driver-test-web.tgz && rm driver-test-web.tgz

# Backend: Python packages
cd /opt/driver-test-web/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Frontend: build the kiosk + admin pages (the backend serves them)
cd /opt/driver-test-web/frontend
npm ci
npm run build
```

---

## Step 4: Create the settings file (.env)

Make two random secrets and write them down:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # use as DEVICE_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # use as JWT_SECRET
```

Create the file:

```bash
cp /opt/driver-test-web/.env.example /opt/driver-test-web/.env
nano /opt/driver-test-web/.env
```

Fill it in:

```
DATABASE_URL=sqlite:///./data/driver_test.db
DEVICE_KEY=<first secret>
JWT_SECRET=<second secret>
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=<a strong password for the admin login>
CORS_ORIGINS=
```

Save with **Ctrl+O**, **Enter**, then exit with **Ctrl+X**.

- `DEVICE_KEY` is the password the track laptop uses. You'll put the **same value** on the track laptop in Step 8.
- The admin account is created the first time the app starts, so pick a strong `ADMIN_PASSWORD` **before**
  the first start. Editing `ADMIN_PASSWORD` later does not change an existing account. (The **Staff** page for
  changing passwords and adding staff is hidden in the admin panel for now; see `frontend/src/admin/AdminApp.tsx`.)

Lock the file and hand the project to the app user:

```bash
chown -R driver:driver /opt/driver-test-web
chmod 600 /opt/driver-test-web/.env
```

---

## Step 5: Run the backend as a service

This starts the app automatically when the server boots and restarts it if it crashes.

```bash
nano /etc/systemd/system/driver-test.service
```

Paste:

```ini
[Unit]
Description=Driver Test backend
After=network.target

[Service]
User=driver
WorkingDirectory=/opt/driver-test-web/backend
ExecStart=/opt/driver-test-web/backend/.venv/bin/python -m uvicorn app.asgi:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Start it:

```bash
systemctl daemon-reload
systemctl enable --now driver-test
systemctl status driver-test        # should say "active (running)"
curl -I http://127.0.0.1:8000/      # should say 200 OK
```

**Always keep `--workers 1`.** The live game state lives in the program's memory, so a second copy would
break games.

The database is created automatically at `/opt/driver-test-web/backend/data/driver_test.db`.

---

## Step 6: Turn on HTTPS with Caddy

Caddy gets a free HTTPS certificate and renews it on its own.

```bash
nano /etc/caddy/Caddyfile
```

Replace everything in the file with:

```
drivetest.example.com {
    encode gzip
    reverse_proxy 127.0.0.1:8000
}
```

Then:

```bash
systemctl reload caddy
```

---

## Step 7: Open the firewall

```bash
ufw allow OpenSSH
ufw allow 80
ufw allow 443
ufw enable
```

Port 8000 stays closed to the internet. Only Caddy talks to the backend.

Now open these in a browser:

- Kiosk (tablet): `https://drivetest.example.com/`
- Admin: `https://drivetest.example.com/admin`

Log in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

---

## Step 8: Connect the track laptop

On the **track laptop**, in `C:\Users\Hp\Desktop\opencv\config.py` (or wherever the tracker is):

```python
BACKEND_ENABLED = True
BACKEND_URL = "https://drivetest.example.com"
DEVICE_ID = "track-1"
DEVICE_KEY_ENV = "TRACKER_DEVICE_KEY"   # leave this as it is
```

Then in PowerShell on the track laptop, save the key. Use the **same value as `DEVICE_KEY`** on the server:

```powershell
setx TRACKER_DEVICE_KEY "<the DEVICE_KEY from the server's .env>"
```

Close PowerShell, open a new window, and start the tracker:

```powershell
cd C:\Users\Hp\Desktop\opencv
python monitor.py
```

In **Admin → Live** the track should show **Online** within a few seconds. To test the connection without
playing, run `python tools\check_backend.py` in the opencv folder.

---

## Everyday tasks

**See the logs** (on the server):

```bash
journalctl -u driver-test -f          # live log, Ctrl+C to stop
```

**Restart the app:**

```bash
systemctl restart driver-test
```

**Back up the data** (players, sessions, scores are all in one file):

```bash
mkdir -p /root/backups
cp /opt/driver-test-web/backend/data/driver_test.db /root/backups/driver_test-$(date +%F).db
```

Copy a backup to your PC:

```powershell
scp root@203.0.113.10:/root/backups/driver_test-2026-12-07.db C:\Users\Hp\Desktop\
```

The admin panel also has **Export** for CSV downloads.

**Update to a new version of the code:**

1. On your PC, repeat Step 2 (pack and `scp`).
2. On the server:

```bash
systemctl stop driver-test
cp /opt/driver-test-web/.env /root/env-backup
cp /opt/driver-test-web/backend/data/driver_test.db /root/backups/before-update-$(date +%F).db
cd /opt && tar -xzf driver-test-web.tgz && rm driver-test-web.tgz
cp /root/env-backup /opt/driver-test-web/.env
cd /opt/driver-test-web/backend && .venv/bin/pip install -r requirements.txt
cd /opt/driver-test-web/frontend && npm ci && npm run build
chown -R driver:driver /opt/driver-test-web && chmod 600 /opt/driver-test-web/.env
systemctl start driver-test
```

The pack in Step 2 leaves out `data/`, so unpacking never overwrites your database. Any database changes are
applied automatically at startup.

---

## If something doesn't work

| What you see | Cause and fix |
|---|---|
| Browser can't reach the site | DNS not pointing at the server yet (Step 1), or ports 80/443 closed (Step 7). |
| Browser shows a certificate error | Caddy couldn't get a certificate: the domain must point at this server **before** Step 6. Check `journalctl -u caddy`. |
| `502 Bad Gateway` | The backend isn't running: `systemctl status driver-test` and `journalctl -u driver-test -n 50`. |
| Track shows **Offline** in Admin → Live | `BACKEND_URL` on the track laptop is wrong, or `monitor.py` isn't running. |
| Server log shows `401` for device calls | The key on the track laptop doesn't match `DEVICE_KEY` on the server. Re-run `setx`, open a new PowerShell window, restart `monitor.py`. |
| Can't log in to admin | Wrong email/password. `ADMIN_EMAIL`/`ADMIN_PASSWORD` are only used when no admin exists yet. |
| Everyone gets logged out after a restart | `JWT_SECRET` is empty in `.env`. Set it (Step 4) and restart. |

## Security checklist

- [ ] `DEVICE_KEY` and `JWT_SECRET` are long random values, not short guessable passwords.
- [ ] `ADMIN_PASSWORD` was set to a strong password before the first start.
- [ ] `.env` is never uploaded to GitHub or shared (it's already in `.gitignore`).
- [ ] The site only runs on `https://`. The track laptop uses `https://` in `BACKEND_URL`.
- [ ] Port 8000 is **not** opened in the firewall.
- [ ] You back up `driver_test.db` regularly, at least before and after each event.
