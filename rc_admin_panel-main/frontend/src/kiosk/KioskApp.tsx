import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../lib/api'
import { kioskError } from '../lib/format'
import type { KioskState, LiveMessage, LiveStatus, SessionStart, SessionView } from '../lib/types'
import { useLiveSocket } from '../lib/useLiveSocket'
import { Countdown } from './Countdown'
import { RegisterForm } from './RegisterForm'
import { LiveScreen, ResultScreen } from './screens'

export const INACTIVITY_MS = 60_000

type Screen =
  | { name: 'register' }
  | { name: 'countdown'; session: SessionStart }
  | { name: 'live'; session: SessionStart }
  | { name: 'result'; session: SessionStart }

function useInactivity(active: boolean, ms: number, onIdle: () => void) {
  const cb = useRef(onIdle)
  cb.current = onIdle
  useEffect(() => {
    if (!active) return
    let t = setTimeout(() => cb.current(), ms)
    const reset = () => {
      clearTimeout(t)
      t = setTimeout(() => cb.current(), ms)
    }
    const evs = ['pointerdown', 'keydown', 'input', 'touchstart'] as const
    evs.forEach((e) => window.addEventListener(e, reset, { passive: true }))
    return () => {
      clearTimeout(t)
      evs.forEach((e) => window.removeEventListener(e, reset))
    }
  }, [active, ms])
}

/** Why a new game can't start right now (shown on the form), or null when the track is free. */
function trackNotice(state: KioskState | undefined, live: LiveStatus | null): string | null {
  if (!state) return 'Connecting…'
  if (!state.kiosk_open) return 'Registration is closed right now.'
  if (!state.device_online) return 'Track offline. Please ask a staff member.'
  if (state.busy) {
    const driver = live?.driver ?? state.current?.driver
    return driver ? `Track in use – ${driver} is driving. Please wait.` : 'Track in use. Please wait.'
  }
  return null
}

export function KioskApp() {
  const qc = useQueryClient()
  const stateQ = useQuery({
    queryKey: ['kiosk-state'],
    queryFn: () => api<KioskState>('/api/kiosk/state'),
    refetchInterval: 5000,
  })
  const [live, setLive] = useState<LiveStatus | null>(null)
  const [screen, setScreen] = useState<Screen>({ name: 'register' })
  const [formKey, setFormKey] = useState(0)
  // Name + phone live only in memory for "Play again"; never written to storage.
  const player = useRef<{ name: string; phone: string } | null>(null)
  const [againBusy, setAgainBusy] = useState(false)
  const [againError, setAgainError] = useState<string | null>(null)

  const onMessage = useCallback(
    (m: LiveMessage) => {
      switch (m.type) {
        case 'hello':
          qc.setQueryData(['kiosk-state'], m.state)
          break
        case 'status': {
          setLive(m)
          const cached = qc.getQueryData<KioskState>(['kiosk-state'])
          if (!cached || cached.busy !== m.busy || !cached.device_online) qc.invalidateQueries({ queryKey: ['kiosk-state'] })
          break
        }
        case 'device':
          if (!m.online) setLive(null)
          qc.invalidateQueries({ queryKey: ['kiosk-state'] })
          break
        case 'kiosk':
        case 'session':
          qc.invalidateQueries({ queryKey: ['kiosk-state'] })
          if (m.type === 'session') qc.invalidateQueries({ queryKey: ['session', m.session_id] })
          break
        case 'result':
          qc.invalidateQueries({ queryKey: ['kiosk-state'] })
          qc.invalidateQueries({ queryKey: ['session', m.session_id] })
          break
      }
    },
    [qc],
  )
  useLiveSocket('/ws/live', onMessage)

  /** Back to an empty registration form (forgets the previous player). */
  const reset = useCallback(() => {
    player.current = null
    setAgainError(null)
    setAgainBusy(false)
    qc.removeQueries({ queryKey: ['session'] })
    setFormKey((k) => k + 1)
    setScreen({ name: 'register' })
  }, [qc])

  useInactivity(screen.name === 'register', INACTIVITY_MS, reset)

  const activeSession = screen.name === 'register' ? null : screen.session
  const sessionQ = useQuery({
    queryKey: ['session', activeSession?.session_id],
    queryFn: () => api<SessionView>(`/api/sessions/${activeSession!.session_id}`),
    enabled: !!activeSession && screen.name !== 'countdown',
    refetchInterval: screen.name === 'live' ? 2000 : false,
  })

  // Live -> Result when the device's result is stored (WS push or polling fallback).
  useEffect(() => {
    if (screen.name !== 'live' || !sessionQ.data) return
    if (sessionQ.data.status === 'FINISHED') setScreen({ name: 'result', session: screen.session })
    else if (sessionQ.data.status === 'FAILED') reset()
  }, [screen, sessionQ.data, reset])

  const myLive = live && activeSession && live.session_id === activeSession.session_id ? live : null
  const state = stateQ.data

  async function playAgain() {
    if (!player.current) return
    setAgainBusy(true)
    setAgainError(null)
    try {
      const s = await api<SessionStart>('/api/sessions', {
        method: 'POST',
        body: { name: player.current.name, phone: player.current.phone, consent: true },
      })
      setScreen({ name: 'countdown', session: s })
    } catch (e) {
      setAgainError(kioskError(e instanceof ApiError ? e.code : undefined))
    } finally {
      setAgainBusy(false)
    }
  }

  return (
    <div className="h-full bg-gradient-to-b from-header-top via-ink-900 to-ink-900">
      {screen.name === 'register' && (
        // Scrolls when the form is taller than the screen (phones); my-auto on the form keeps it centred otherwise.
        <div className="kiosk flex h-full overflow-y-auto p-5 sm:p-10 [&>form]:my-auto">
          <RegisterForm
            key={formKey}
            notice={trackNotice(state, live)}
            onStarted={(s, name, phone) => {
              player.current = { name, phone }
              setScreen({ name: 'countdown', session: s })
            }}
          />
        </div>
      )}
      {screen.name === 'countdown' && (
        <Countdown
          key={screen.session.session_id}
          seconds={screen.session.countdown_s}
          correction={myLive?.state === 'COUNTDOWN' ? myLive.countdown_left : null}
          running={myLive?.state === 'RUNNING' || myLive?.state === 'OVERTIME'}
          driver={myLive?.driver ?? undefined}
          attempt={screen.session.attempt}
          maxAttempts={screen.session.max_attempts}
          onDone={() => setScreen({ name: 'live', session: screen.session })}
        />
      )}
      {screen.name === 'live' && (
        <LiveScreen
          key={screen.session.session_id}
          live={myLive}
          attempt={screen.session.attempt}
          maxAttempts={screen.session.max_attempts}
        />
      )}
      {screen.name === 'result' && sessionQ.data && (
        <ResultScreen
          key={screen.session.session_id}
          view={sessionQ.data}
          autoReturnS={state?.result_screen_s ?? 20}
          canPlayAgain={!!state && state.device_online && !state.busy && state.kiosk_open}
          playAgainBusy={againBusy}
          playAgainError={againError}
          onPlayAgain={playAgain}
          onDone={reset}
        />
      )}
    </div>
  )
}
