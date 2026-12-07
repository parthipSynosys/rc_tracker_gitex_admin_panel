import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, ApiError } from '../lib/api'
import { fmtScore, kioskError } from '../lib/format'
import { DurationEstimator, fmtRemaining } from '../lib/gameClock'
import type { LiveStatus, PlayerResults, SessionView } from '../lib/types'
import { ResultsPopup } from './ResultsPopup'

/** Live game: attempt + the same countdown as the track screen (MM:SS.mmm, red in overtime). */
export function LiveScreen({
  live,
  attempt,
  maxAttempts,
  onPlayAgain,
  playAgainBusy = false,
  playAgainError = null,
}: {
  live: LiveStatus | null
  attempt: number
  maxAttempts: number
  /** Offered in overtime (only when the player has another chance): ends this game, starts the next one. */
  onPlayAgain?: () => void
  playAgainBusy?: boolean
  playAgainError?: string | null
}) {
  const est = useRef(new DurationEstimator())
  // Local model of the device's elapsed time: base value + time since we received it.
  const base = useRef<{ elapsed: number; at: number; ticking: boolean } | null>(null)
  const [, setTick] = useState(0)

  useEffect(() => {
    if (!live || live.elapsed_s === null || live.elapsed_s === undefined) return
    const ticking = live.state === 'RUNNING' || live.state === 'OVERTIME'
    if (ticking) est.current.add(live.elapsed_s, live.clock)
    const now = performance.now()
    const b = base.current
    const predicted = b ? b.elapsed + (b.ticking ? (now - b.at) / 1000 : 0) : null
    // elapsed_s is rounded to 0.1 s: only re-sync on a real difference, so the display never jitters.
    if (predicted === null || !ticking || !b?.ticking || Math.abs(predicted - live.elapsed_s) > 0.15) {
      base.current = { elapsed: live.elapsed_s, at: now, ticking }
    } else if (b) {
      b.ticking = ticking
    }
  }, [live])

  useEffect(() => {
    let raf = 0
    const loop = () => {
      setTick((t) => (t + 1) % 1_000_000)
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [])

  const duration = est.current.estimate()
  const b = base.current
  let text: [string, string] | null = null
  let overtime = false
  let lastTen = false // amber in the last 10 s, like the track screen
  if (duration !== null && b) {
    const elapsed = b.elapsed + (b.ticking ? (performance.now() - b.at) / 1000 : 0)
    const remaining = duration - elapsed
    overtime = remaining < 0
    lastTen = !overtime && remaining <= 10
    text = fmtRemaining(remaining)
  }
  if (live?.state === 'OVERTIME') overtime = true
  return (
    <div className="kiosk flex h-full flex-col items-center justify-center gap-6 p-5 text-center sm:gap-8 sm:p-10" data-testid="live">
      <div className="text-xl uppercase tracking-widest text-slate-400 sm:text-3xl">
        Attempt {attempt} of {maxAttempts}
      </div>
      <div className={`text-lg font-semibold uppercase tracking-[0.3em] sm:text-2xl ${overtime ? 'text-red-400' : 'text-slate-400'}`}>
        {overtime ? 'Overtime' : 'Time remaining'}
      </div>
      <div className={`font-black leading-none tabular ${overtime ? 'text-red-400' : lastTen ? 'text-amber-300' : ''}`} data-testid="clock">
        <span className="text-[4.5rem] sm:text-[10rem]">{text ? text[0] : live?.clock ?? '--:--'}</span>
        {text && <span className="text-[2.25rem] text-brand sm:text-[5rem]">{text[1]}</span>}
      </div>
      {onPlayAgain && (overtime || playAgainBusy) && (
        <div className="flex w-full max-w-xl flex-col gap-3">
          {playAgainError && <div role="alert" className="text-lg text-amber-300 sm:text-2xl">{playAgainError}</div>}
          <button className="btn-primary h-16 text-2xl sm:h-24 sm:text-3xl" disabled={playAgainBusy} onClick={onPlayAgain}>
            {playAgainBusy ? 'Starting next attempt…' : 'Play again'}
          </button>
        </div>
      )}
    </div>
  )
}

export function ResultScreen({
  view,
  autoReturnS,
  canPlayAgain,
  paused = false,
  playAgainBusy,
  playAgainError,
  onPlayAgain,
  onDone,
}: {
  view: SessionView
  autoReturnS: number
  canPlayAgain: boolean
  /** Freeze the Done countdown (track busy with another game, or this player's next game is starting). */
  paused?: boolean
  playAgainBusy: boolean
  playAgainError: string | null
  onPlayAgain: () => void
  onDone: () => void
}) {
  const [left, setLeft] = useState(autoReturnS)
  // All attempts + best score: shown when the player is done, and right away after their last attempt.
  const [summaryOpen, setSummaryOpen] = useState(view.attempts_left <= 0)
  const summaryQ = useQuery({
    queryKey: ['summary', view.session_id],
    queryFn: () => api<PlayerResults>(`/api/sessions/${view.session_id}/summary`),
    enabled: summaryOpen,
  })
  useEffect(() => {
    if (paused || summaryOpen) return
    const id = setInterval(() => setLeft((l) => l - 1), 1000)
    return () => clearInterval(id)
  }, [paused, summaryOpen])
  useEffect(() => {
    if (left <= 0 && !playAgainBusy && !paused && !summaryOpen) setSummaryOpen(true)
  }, [left, playAgainBusy, paused, summaryOpen])

  const hasScore = view.score_total !== null
  return (
    <div className="kiosk flex h-full flex-col items-center gap-6 overflow-auto p-5 sm:gap-8 sm:p-10" data-testid="result">
      <div className="text-center text-xl text-slate-400 sm:text-3xl">
        {view.display_name} · Attempt {view.attempt} of {view.max_attempts}
      </div>
      {hasScore ? (
        <div className="text-center">
          <span className="text-[6rem] font-black leading-none text-brand tabular sm:text-[10rem]" data-testid="final-score">
            {fmtScore(view.score_total)}
          </span>
          <span className="text-4xl font-bold text-slate-400 sm:text-6xl">/{fmtScore(view.score_available ?? 100)}</span>
        </div>
      ) : (
        <div className="text-center">
          <div className="text-5xl font-black text-slate-300 sm:text-7xl" data-testid="final-score">No score</div>
        </div>
      )}
      {paused && (
        <div className="text-center text-lg text-slate-400 sm:text-2xl" data-testid="result-paused">
          Track in use – please wait.
        </div>
      )}
      {playAgainError && <div role="alert" className="text-center text-lg text-amber-300 sm:text-2xl">{playAgainError}</div>}
      <div className="flex w-full max-w-4xl flex-col gap-4 sm:flex-row sm:gap-6">
        {view.attempts_left > 0 && (
          <button className="btn-primary h-16 flex-1 text-2xl sm:h-24 sm:text-3xl" disabled={!canPlayAgain || playAgainBusy} onClick={onPlayAgain}>
            {playAgainBusy ? 'Starting…' : 'Play again'}
          </button>
        )}
        <button className="btn-ghost h-16 flex-1 text-2xl sm:h-24 sm:text-3xl" onClick={() => setSummaryOpen(true)}>
          Done ({Math.max(0, left)})
        </button>
      </div>
      {summaryOpen && (
        <ResultsPopup
          title={`${view.display_name} – your results`}
          results={summaryQ.data}
          error={summaryQ.error ? kioskError(summaryQ.error instanceof ApiError ? summaryQ.error.code : undefined) : null}
          closeLabel="Finish"
          autoCloseS={autoReturnS}
          paused={paused}
          onClose={onDone}
          onPlayAgain={onPlayAgain}
          canPlayAgain={canPlayAgain}
          playAgainBusy={playAgainBusy}
          playAgainError={playAgainError}
        />
      )}
    </div>
  )
}
