import { spawn } from 'node:child_process'

/** Starts the device simulator after the backend webServer is up; returns the teardown. */
export default async function globalSetup() {
  const [cmd, ...args] = JSON.parse(process.env.E2E_SIM_CMD!) as string[]
  const child = spawn(cmd, args, { cwd: process.env.E2E_SIM_CWD, stdio: ['ignore', 'pipe', 'pipe'] })
  child.stdout?.on('data', (d) => process.env.E2E_SIM_VERBOSE && process.stdout.write(`[sim] ${d}`))
  child.stderr?.on('data', (d) => process.stderr.write(`[sim] ${d}`))
  child.on('exit', (code) => code && code !== 0 && console.error(`[sim] exited with ${code}`))
  return async () => {
    child.kill()
  }
}
