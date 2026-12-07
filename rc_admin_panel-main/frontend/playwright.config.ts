import { defineConfig, devices } from '@playwright/test'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

// Runs the real backend (serving the built frontend from ../frontend/dist) plus the device simulator.
// Build first: npm run build
const PORT = Number(process.env.E2E_PORT ?? 8765)
const BASE = `http://127.0.0.1:${PORT}`
const KEY = 'e2e-device-key'
const backendDir = path.resolve(here, '../backend')
const python =
  process.env.PYTHON ?? path.join(backendDir, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const db = path.join(os.tmpdir(), `dtw-e2e-${process.pid}-${Date.now()}.db`).replace(/\\/g, '/')

// Simulator settings for e2e/global-setup.ts (it has no HTTP port, so it is not a webServer)
process.env.E2E_SIM_CMD = JSON.stringify([python, 'tools/device_simulator.py', '--url', BASE, '--key', KEY, '--game-s', '4', '5', '--seed', '7'])
process.env.E2E_SIM_CWD = backendDir

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',
  timeout: 90_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: BASE,
    ...devices['Desktop Chrome'],
    viewport: { width: 1280, height: 900 },
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: `"${python}" -m uvicorn app.asgi:app --host 127.0.0.1 --port ${PORT} --workers 1`,
      cwd: backendDir,
      url: `${BASE}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        DATABASE_URL: `sqlite:///${db}`,
        DEVICE_KEY: KEY,
        JWT_SECRET: 'e2e-jwt-secret-0123456789abcdef0123456789',
        ADMIN_EMAIL: 'admin@e2e.local',
        ADMIN_PASSWORD: 'e2e-admin-pass',
        FRONTEND_DIST: path.resolve(here, 'dist'),
        LOG_LEVEL: 'WARNING',
      },
    },
  ],
})
