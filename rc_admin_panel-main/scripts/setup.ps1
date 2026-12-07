# One-time setup on Windows (PowerShell):  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location "$root\backend"
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
Set-Location "$root\frontend"
npm install
npm run build
if (-not (Test-Path "$root\.env")) { Copy-Item "$root\.env.example" "$root\.env"; Write-Host "Created .env - edit DEVICE_KEY, JWT_SECRET, ADMIN_EMAIL, ADMIN_PASSWORD" }
Write-Host "Done. Start with scripts\run-backend.cmd"
