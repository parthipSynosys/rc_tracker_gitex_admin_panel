@echo off
rem Fake track for demos: behaves like monitor.py over the device contract.
rem Extra args are passed through, e.g.:  run-simulator.cmd --no-sensor   or   --reject busy
cd /d "%~dp0..\backend"
call .venv\Scripts\activate.bat
python tools\device_simulator.py %*
