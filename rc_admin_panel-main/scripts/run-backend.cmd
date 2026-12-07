@echo off
rem Starts the backend (serves kiosk at / and admin at /admin) on all interfaces, port 8000.
rem ONE worker only: long-poll waiters and websocket clients live in memory.
cd /d "%~dp0..\backend"
call .venv\Scripts\activate.bat
python -m uvicorn app.asgi:app --host 0.0.0.0 --port 8000 --workers 1
