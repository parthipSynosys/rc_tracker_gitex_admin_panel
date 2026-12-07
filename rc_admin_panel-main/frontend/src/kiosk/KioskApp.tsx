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
/** Give up waiting for the countdown/failed event of a START-button hand-off after this long. */
export const HANDOFF_WAIT_MS = 15_000
/** Give up starting the next attempt automatically (Play again in overtime) after this long. */
export const AUTO_AGAIN_WAIT_MS = 20_000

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
  // Session the track's START button is starting for the player on the result screen (until its ack).
  const [handoff, setHandoff] = useState<string | null>(null)
  // "Play again" in overtime: the track was asked to end this game; start the next attempt once it has.
  const [autoAgain, setAutoAgain] = useState(false)
  const [endBusy, setEndBusy] = useState(false)
  const [endError, setEndError] = useState<string | null>(null)
  const screenRef = useRef(screen)
  screenRef.current = screen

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
          qc.invalidateQueries({ queryKey: ['kiosk-state'] })
          break
        case 'session': {
          qc.invalidateQueries({ queryKey: ['kiosk-state'] })
          qc.invalidateQueries({ queryKey: ['session', m.session_id] })
          // START pressed on the track while this player is still on the result screen: their next
          // attempt was started by the backend. Same as "Play again" once the device accepted it.
          const cur = screenRef.current
          if (cur.name !== 'result' && cur.name !== 'live') break
          const prev = cur.session
          if (!m.previous_session_id || m.previous_session_id !== prev.session_id) break
          if (m.event === 'pending') {
            setHandoff(m.session_id)
          } else if (m.event === 'countdown') {
            const maxAttempts = m.max_attempts ?? prev.max_attempts
            const attempt = m.attempt ?? prev.attempt + 1
            setHandoff(null)
            setAgainError(null)
            setScreen({
              name: 'countdown',
              session: {
                session_id: m.session_id,
                attempt,
                max_attempts: maxAttempts,
                attempts_left_after: Math.max(0, maxAttempts - attempt),
                countdown_s: qc.getQueryData<KioskState>(['kiosk-state'])?.countdown_s ?? prev.countdown_s,
              },
            })
          } else if (m.event === 'failed') {
            setHandoff(null)
          }
          break
        }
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
    setHandoff(null)
    setAutoAgain(false)
    setEndError(null)
    qc.removeQueries({ queryKey: ['session'] })
    setFormKey((k) => k + 1)
    setScreen({ name: 'register' })
  }, [qc])

  useInactivity(screen.name === 'register', INACTIVITY_MS, reset)

  // Safety net if the hand-off's countdown/failed event is lost (socket drop): stop waiting for it.
  useEffect(() => {
    if (!handoff) return
    const t = setTimeout(() => setHandoff(null), HANDOFF_WAIT_MS)
    return () => clearTimeout(t)
  }, [handoff])

  // Safety net: the track never ended the game (or never got free) after Play again in overtime.
  useEffect(() => {
    if (!autoAgain) return
    const t = setTimeout(() => setAutoAgain(false), AUTO_AGAIN_WAIT_MS)
    return () => clearTimeout(t)
  }, [autoAgain])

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
    if (sessionQ.data.status === 'FINISHED') {
      setEndError(null)
      setScreen({ name: 'result', session: screen.session })
    }
    else if (sessionQ.data.status === 'FAILED') reset()
  }, [screen, sessionQ.data, reset])

  const myLive = live && activeSession && live.session_id === activeSession.session_id ? live : null
  const state = stateQ.data
  // The result screen's session is over, so a busy track means another game: a local test game
  // (session_id null) or this player's next attempt being started from the track. Either way the
  // player must not be sent away while it runs; Play again comes back once the track is free.
  const trackBusyElsewhere = !!state?.busy && state.current?.session_id !== activeSession?.session_id
  const resultPaused = handoff !== null || trackBusyElsewhere || autoAgain
  const canPlayAgain = !!state && state.device_online && !state.busy && state.kiosk_open && !handoff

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

  /** Play again during overtime: the track ends this game (its score is kept), then the next attempt starts. */
  async function endAndPlayAgain() {
    if (screen.name !== 'live' || endBusy || autoAgain) return
    setEndBusy(true)
    setEndError(null)
    try {
      await api(`/api/sessions/${screen.session.session_id}/end`, { method: 'POST' })
      setAutoAgain(true)
    } catch (e) {
      setEndError(kioskError(e instanceof ApiError ? e.code : undefined))
    } finally {
      setEndBusy(false)
    }
  }

  // The ended game's result is on screen: start the next attempt as soon as the track is free.
  const playAgainRef = useRef(playAgain)
  playAgainRef.current = playAgain
  useEffect(() => {
    if (screen.name !== 'result' || !autoAgain || !canPlayAgain || againBusy) return
    setAutoAgain(false)
    void playAgainRef.current()
  }, [screen.name, autoAgain, canPlayAgain, againBusy])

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
          onPlayAgain={screen.session.attempts_left_after > 0 && player.current ? endAndPlayAgain : undefined}
          playAgainBusy={endBusy || autoAgain}
          playAgainError={endError}
        />
      )}
      {screen.name === 'result' && sessionQ.data && (
        <ResultScreen
          key={screen.session.session_id}
          view={sessionQ.data}
          autoReturnS={state?.result_screen_s ?? 20}
          canPlayAgain={canPlayAgain}
          paused={resultPaused}
          playAgainBusy={againBusy || autoAgain}
          playAgainError={againError}
          onPlayAgain={playAgain}
          onDone={reset}
        />
      )}
    </div>
  )
}
