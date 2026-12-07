import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { KioskState, LiveMessage, SessionStart, SessionView } from '../lib/types'

// The socket is replaced by a handle the test pushes messages through.
const socket = vi.hoisted(() => ({ handler: null as ((m: LiveMessage) => void) | null }))
vi.mock('../lib/useLiveSocket', () => ({
  useLiveSocket: (_path: string | null, onMessage: (m: LiveMessage) => void) => {
    socket.handler = onMessage
    return true
  },
}))
// Registration itself is covered by RegisterForm.test.tsx: here a button "registers" Aisha.
const FIRST: SessionStart = { session_id: 's1', attempt: 1, max_attempts: 3, attempts_left_after: 2, countdown_s: 6 }
vi.mock('./RegisterForm', () => ({
  RegisterForm: ({ onStarted }: { onStarted: (s: SessionStart, name: string, phone: string) => void }) => (
    <button onClick={() => onStarted(FIRST, 'Aisha Khan', '0501234567')}>register</button>
  ),
}))

import { KioskApp } from './KioskApp'

let kiosk: KioskState
const view = (id: string, attempt: number): SessionView => ({
  session_id: id, status: 'FINISHED', display_name: 'Aisha K.', attempt, max_attempts: 3,
  attempts_left: 3 - attempt, end_reason: 'finish', elapsed_s: 30, overtime_s: 0, clock: '0:30',
  sensor_connected: true, score_total: 82, score_available: 100, categories: [], counts: null, rank: 1, best_score: 82,
})
const sessionPosts: unknown[] = []

function mockBackend() {
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    let body: unknown = {}
    if (url === '/api/kiosk/state') body = kiosk
    else if (url === '/api/sessions/s1') body = view('s1', 1)
    else if (url === '/api/sessions' && init?.method === 'POST') {
      sessionPosts.push(JSON.parse(String(init.body)))
      body = { session_id: 's3', attempt: 2, max_attempts: 3, attempts_left_after: 1, countdown_s: 6 }
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  }))
}

const send = (m: LiveMessage) => act(() => socket.handler!(m))
const status = (over: Partial<Extract<LiveMessage, { type: 'status' }>>): LiveMessage => ({
  type: 'status', device_id: 'track-1', online: true, busy: false, session_id: null, state: 'IDLE',
  countdown_left: null, clock: '0:00', elapsed_s: 0, live_score: null, events: null, sensor_connected: true,
  driver: null, attempt: null, max_attempts: null, active_session_id: null, ...over,
})
const sleep = (ms: number) => act(() => new Promise((r) => setTimeout(r, ms)))

/** Register, let the device run attempt 1 and post its result: ends on the result screen. */
async function toResultScreen() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><KioskApp /></QueryClientProvider>)
  await userEvent.setup().click(await screen.findByRole('button', { name: 'register' }))
  expect(screen.getByTestId('countdown-value')).toBeInTheDocument()
  send(status({ busy: true, session_id: 's1', state: 'RUNNING', active_session_id: 's1' })) // GO -> live
  await screen.findByTestId('result', {}, { timeout: 3000 })
  expect(screen.getByText('Aisha K. · Attempt 1 of 3')).toBeInTheDocument()
}

describe('KioskApp result screen', () => {
  beforeEach(() => {
    kiosk = {
      device_online: true, busy: false, kiosk_open: true, event_name: 'Test', countdown_s: 6, max_attempts: 3,
      result_screen_s: 1, leaderboard_size: 10, default_phone_region: 'AE', current: null,
    }
    sessionPosts.length = 0
    mockBackend()
  })
  afterEach(() => vi.unstubAllGlobals())

  it('switches to the countdown when START on the track starts this player\'s next attempt', async () => {
    await toResultScreen()

    // Not for this result screen: ignored
    send({ type: 'session', event: 'countdown', session_id: 'x2', attempt: 2, max_attempts: 3, previous_session_id: 'other' })
    expect(screen.getByTestId('result')).toBeInTheDocument()

    // START pressed: the backend reserved attempt 2. The Done timer (1 s) must not send the player away
    // while the device acks, even before the kiosk state says the track is busy.
    send({ type: 'session', event: 'pending', session_id: 's2', driver: 'Aisha K.', attempt: 2, max_attempts: 3, previous_session_id: 's1' })
    await sleep(1600)
    expect(screen.getByTestId('result')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Play again' })).toBeDisabled()

    send({ type: 'session', event: 'countdown', session_id: 's2', driver: 'Aisha K.', attempt: 2, max_attempts: 3, previous_session_id: 's1' })
    expect(screen.queryByTestId('result')).not.toBeInTheDocument()
    expect(screen.getByTestId('countdown-value')).toHaveTextContent('6')
    expect(screen.getByText('Attempt 2 of 3')).toBeInTheDocument()
    expect(sessionPosts).toEqual([]) // started by the track, not by a kiosk request
  })

  it('stays on the result screen if the hand-off fails, and the timer runs again', async () => {
    await toResultScreen()
    send({ type: 'session', event: 'pending', session_id: 's2', attempt: 2, max_attempts: 3, previous_session_id: 's1' })
    await sleep(1300)
    expect(screen.getByTestId('result')).toBeInTheDocument()
    send({ type: 'session', event: 'failed', session_id: 's2', attempt: 2, max_attempts: 3, previous_session_id: 's1' })
    await waitFor(() => expect(screen.queryByTestId('result')).not.toBeInTheDocument(), { timeout: 2000 })
    expect(screen.getByRole('button', { name: 'register' })).toBeInTheDocument()
  })

  it('pauses the Done countdown during a local game and re-enables Play again afterwards', async () => {
    await toResultScreen()
    // Admin presses START, nobody was queued: the tracker runs a local game with session_id null.
    kiosk = { ...kiosk, busy: true, current: { ...emptyCurrent, state: 'RUNNING' } }
    send(status({ busy: true, state: 'RUNNING' }))
    await screen.findByTestId('result-paused')
    expect(screen.getByRole('button', { name: 'Play again' })).toBeDisabled()
    await sleep(1600) // longer than result_screen_s
    expect(screen.getByTestId('result')).toBeInTheDocument()

    // Local game over: track free again
    kiosk = { ...kiosk, busy: false, current: null }
    send(status({ busy: false, state: 'IDLE' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Play again' })).toBeEnabled())
    await userEvent.setup().click(screen.getByRole('button', { name: 'Play again' }))
    expect(sessionPosts).toEqual([{ name: 'Aisha Khan', phone: '0501234567', consent: true }])
    expect(await screen.findByText('Attempt 2 of 3')).toBeInTheDocument()
  })
})

const emptyCurrent = {
  session_id: null, driver: null, attempt: null, max_attempts: null, status: null, state: null, clock: null,
  elapsed_s: null, countdown_left: null, live_score: null, events: null, sensor_connected: null,
}
