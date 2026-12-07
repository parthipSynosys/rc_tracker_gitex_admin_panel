import { useEffect, useState } from 'react'
import { fmtScore, fmtTime } from '../lib/format'
import type { PlayerResults } from '../lib/types'

type Props = {
  title: string
  /** undefined while loading */
  results: PlayerResults | undefined
  error?: string | null
  closeLabel: string
  /** Close by itself after this many seconds (kiosk result flow). */
  autoCloseS?: number
  /** Freeze the auto-close countdown. */
  paused?: boolean
  onClose: () => void
  /** Offer "Play again" (shown only while the player has chances left). */
  onPlayAgain?: () => void
  canPlayAgain?: boolean
  playAgainBusy?: boolean
  playAgainError?: string | null
}

/** Popup with every played attempt and the best score among them. */
export function ResultsPopup({
  title,
  results,
  error = null,
  closeLabel,
  autoCloseS,
  paused = false,
  onClose,
  onPlayAgain,
  canPlayAgain = false,
  playAgainBusy = false,
  playAgainError = null,
}: Props) {
  const [left, setLeft] = useState(autoCloseS ?? 0)
  useEffect(() => {
    if (!autoCloseS || paused || playAgainBusy) return
    const id = setInterval(() => setLeft((l) => l - 1), 1000)
    return () => clearInterval(id)
  }, [autoCloseS, paused, playAgainBusy])
  useEffect(() => {
    if (autoCloseS && left <= 0 && !paused && !playAgainBusy) onClose()
  }, [autoCloseS, left, paused, playAgainBusy, onClose])

  const best = results?.attempts.find((a) => a.attempt === results.best_attempt)
  const entries = results?.raffle_entries ?? 0
  const showPlayAgain = !!onPlayAgain && !!results && results.attempts_left > 0
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 sm:p-8">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="results-title"
        className="kiosk card flex max-h-full w-full max-w-2xl flex-col gap-5 overflow-auto p-6 sm:gap-6 sm:p-10"
        data-testid="results-popup"
      >
        <h2 id="results-title" className="text-center text-3xl font-black sm:text-4xl">
          {title}
        </h2>

        {error && <div role="alert" className="text-center text-lg text-amber-300 sm:text-2xl">{error}</div>}
        {!results && !error && <div className="text-center text-xl text-slate-400">Loading…</div>}

        {results && (
          <>
            <div className="text-center" data-testid="best-score">
              <div className="text-lg uppercase tracking-widest text-slate-400 sm:text-2xl">Best score</div>
              {results.best_score !== null ? (
                <div>
                  <span className="text-7xl font-black leading-none text-brand tabular sm:text-8xl">
                    {fmtScore(results.best_score)}
                  </span>
                  <span className="text-3xl font-bold text-slate-400 sm:text-4xl">
                    /{fmtScore(best?.score_available ?? 100)}
                  </span>
                </div>
              ) : (
                <div className="text-5xl font-black text-slate-300 sm:text-6xl">No score</div>
              )}
              {results.rank !== null && (
                <div className="mt-2 text-xl text-slate-400 sm:text-2xl">Leaderboard rank #{results.rank}</div>
              )}
            </div>

            <table className="w-full text-xl sm:text-2xl">
              <thead>
                <tr className="text-left text-base uppercase tracking-wide text-slate-400 sm:text-lg">
                  <th className="px-3 py-2 font-semibold">Attempt</th>
                  <th className="px-3 py-2 text-right font-semibold">Score</th>
                  <th className="px-3 py-2 text-right font-semibold">Time</th>
                </tr>
              </thead>
              <tbody>
                {results.attempts.map((a) => {
                  const isBest = a.attempt === results.best_attempt
                  return (
                    <tr key={a.attempt} className={isBest ? 'bg-brand/15 font-bold' : 'border-t border-ink-600'} data-testid={`attempt-${a.attempt}`}>
                      <td className="px-3 py-3">
                        {a.attempt} of {results.max_attempts}
                        {isBest && <span className="ml-3 rounded-md bg-brand px-2 py-0.5 text-base text-white">Best</span>}
                      </td>
                      <td className="px-3 py-3 text-right tabular">
                        {a.score_total !== null ? `${fmtScore(a.score_total)}/${fmtScore(a.score_available ?? 100)}` : 'No score'}
                      </td>
                      <td className="px-3 py-3 text-right tabular">{fmtTime(a.elapsed_s)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>

            <div className="text-center text-lg text-slate-400 sm:text-2xl">
              {results.attempts_left > 0
                ? `${results.attempts_left} of ${results.max_attempts} chances left`
                : 'All chances used. Thanks for playing!'}
            </div>

            {entries > 0 && (
              <div className="rounded-xl border border-brand/40 bg-brand/10 px-4 py-3 text-center text-lg sm:text-2xl" data-testid="raffle-entries">
                🎟️ <span className="font-bold">{entries} {entries === 1 ? 'entry' : 'entries'}</span> in the raffle draw
              </div>
            )}
          </>
        )}

        {playAgainError && showPlayAgain && (
          <div role="alert" className="text-center text-lg text-amber-300 sm:text-2xl">{playAgainError}</div>
        )}
        <div className="flex flex-col gap-4 sm:flex-row">
          {showPlayAgain && (
            <button
              type="button"
              className="btn-primary h-16 flex-1 text-2xl sm:h-20 sm:text-3xl"
              disabled={!canPlayAgain || playAgainBusy}
              onClick={onPlayAgain}
            >
              {playAgainBusy ? 'Starting…' : 'Play again'}
            </button>
          )}
          <button
            type="button"
            className={`${showPlayAgain ? 'btn-ghost' : 'btn-primary'} h-16 flex-1 text-2xl sm:h-20 sm:text-3xl`}
            onClick={onClose}
          >
            {closeLabel}
            {autoCloseS ? ` (${Math.max(0, left)})` : ''}
          </button>
        </div>
      </div>
    </div>
  )
}
