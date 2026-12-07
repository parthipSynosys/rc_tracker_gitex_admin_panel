import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../lib/api'
import { digitsOnly, kioskError } from '../lib/format'
import type { CheckResult, PlayerResults, SessionStart } from '../lib/types'
import { ResultsPopup } from './ResultsPopup'

type Props = {
  onStarted: (s: SessionStart, name: string, phone: string) => void
  onCancel?: () => void
  /** Track/kiosk status shown above the form; when set, Submit is disabled. */
  notice?: string | null
  checkDelayMs?: number
}

export function validName(name: string): boolean {
  const n = name.trim().replace(/\s+/g, ' ')
  return n.length >= 1 && n.length <= 40
}

/** Any 4-15 digits are accepted (no strict phone validation). */
export function phoneLooksComplete(phone: string): boolean {
  const d = digitsOnly(phone)
  return d.length >= 4 && d.length <= 15
}

export function RegisterForm({ onStarted, onCancel, notice = null, checkDelayMs = 400 }: Props) {
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [check, setCheck] = useState<CheckResult | null>(null)
  const [phoneError, setPhoneError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // A returning player's earlier attempts (same phone = same player).
  const [past, setPast] = useState<PlayerResults | null>(null)
  const [showPast, setShowPast] = useState(false)
  const seq = useRef(0)

  useEffect(() => {
    setCheck(null)
    setPhoneError(null)
    setPast(null)
    setShowPast(false)
    if (!phoneLooksComplete(phone)) return
    const my = ++seq.current
    const ctrl = new AbortController()
    const t = setTimeout(async () => {
      setChecking(true)
      try {
        const r = await api<CheckResult>('/api/players/check', { method: 'POST', body: { phone }, signal: ctrl.signal })
        if (my !== seq.current) return
        setCheck(r)
        if (r.attempts_left < r.max_attempts) {
          // Played before: fetch their results. Best effort - a failure here never blocks registering.
          try {
            const res = await api<PlayerResults>('/api/players/results', { method: 'POST', body: { phone }, signal: ctrl.signal })
            if (my === seq.current && res.attempts.length > 0) {
              setPast(res)
              if (r.attempts_left <= 0) setShowPast(true) // nothing else to do: show them right away
            }
          } catch {
            /* results are optional */
          }
        }
      } catch (e) {
        if ((e as Error).name === 'AbortError' || my !== seq.current) return
        setPhoneError(kioskError(e instanceof ApiError ? e.code : undefined))
      } finally {
        if (my === seq.current) setChecking(false)
      }
    }, checkDelayMs)
    return () => {
      clearTimeout(t)
      ctrl.abort()
    }
  }, [phone, checkDelayMs])

  const noChances = check !== null && check.attempts_left <= 0
  const canSubmit = validName(name) && check !== null && !noChances && !submitting && !notice

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (!canSubmit) return
    setSubmitting(true)
    setError(null)
    try {
      const s = await api<SessionStart>('/api/sessions', { method: 'POST', body: { name: name.trim(), phone, consent: true } }) // no consent checkbox on the kiosk; the backend still requires the flag
      onStarted(s, name.trim(), phone)
    } catch (err) {
      const code = err instanceof ApiError ? err.code : undefined
      setError(kioskError(code))
      if (code === 'NO_ATTEMPTS_LEFT') setCheck((c) => (c ? { ...c, attempts_left: 0 } : c))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
    {showPast && past && (
      <ResultsPopup title="Your results" results={past} closeLabel="Close" onClose={() => setShowPast(false)} />
    )}
    <form onSubmit={submit} className="mx-auto flex w-full max-w-2xl flex-col gap-5 sm:gap-6" noValidate>
      <h1 className="text-4xl font-black sm:text-5xl">Who's driving?</h1>
      {notice && (
        <div className="rounded-xl bg-amber-500/15 p-4 text-lg text-amber-300 sm:text-2xl" data-testid="track-banner">
          {notice}
        </div>
      )}

      <label className="flex flex-col gap-2">
        <span className="text-xl text-slate-300 sm:text-2xl">Name</span>
        <input
          className="input h-16 text-2xl sm:h-20 sm:text-3xl"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={40}
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          placeholder="Your name"
          aria-label="Name"
        />
        {name.length > 0 && !validName(name) && (
          <span className="text-lg text-amber-300 sm:text-xl">Max 40 characters.</span>
        )}
      </label>

      <label className="flex flex-col gap-2">
        <span className="text-xl text-slate-300 sm:text-2xl">Mobile number</span>
        <input
          className="input h-16 text-2xl tabular tracking-wider sm:h-20 sm:text-3xl"
          value={phone}
          onChange={(e) => setPhone(e.target.value.replace(/[^\d+\s()-]/g, ''))}
          inputMode="tel"
          type="tel"
          maxLength={20}
          autoComplete="off"
          placeholder="050 123 4567"
          aria-label="Mobile number"
        />
        <span className="min-h-7 text-lg sm:min-h-8 sm:text-2xl" data-testid="chances" aria-live="polite">
          {checking && <span className="text-slate-400">Checking…</span>}
          {!checking && phoneError && <span className="text-amber-300">{phoneError}</span>}
          {!checking && check && !noChances && (
            <span className="text-green-400">
              You have {check.attempts_left} of {check.max_attempts} chances left
            </span>
          )}
          {!checking && noChances && <span className="text-red-400">No chances left</span>}
        </span>
      </label>
      {!checking && past && (
        <button type="button" className="btn-ghost -mt-2 h-14 self-start px-6 text-xl sm:h-16 sm:text-2xl" onClick={() => setShowPast(true)}>
          See your results
        </button>
      )}

      {error && (
        <div role="alert" className="rounded-xl bg-red-500/15 p-4 text-lg text-red-300 sm:text-2xl">
          {error}
        </div>
      )}

      <div className="flex gap-4">
        {onCancel && (
          <button type="button" className="btn-ghost h-16 flex-1 text-xl sm:h-20 sm:text-2xl" onClick={onCancel}>
            Back
          </button>
        )}
        <button type="submit" className="btn-primary h-16 flex-[2] text-2xl sm:h-20 sm:text-3xl" disabled={!canSubmit}>
          {submitting ? 'Starting…' : 'Submit'}
        </button>
      </div>
    </form>
    </>
  )
}
