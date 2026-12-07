import { useEffect, useRef, useState } from 'react'

export const GO_SHOW_MS = 800

type Props = {
  /** Seconds from the 201 response (countdown_s). */
  seconds: number
  /** Latest countdown_left from /ws/live for this session (integer seconds, null if unknown). */
  correction: number | null
  /** Device reports the game is running: skip straight to GO. */
  running?: boolean
  driver?: string
  attempt?: number
  maxAttempts?: number
  onDone: () => void
}

/** Full-screen 6 -> 1 -> GO!  Starts when mounted (i.e. on the 201), corrected by the device. */
export function Countdown({ seconds, correction, running, driver, attempt, maxAttempts, onDone }: Props) {
  const [end, setEnd] = useState(() => Date.now() + seconds * 1000)
  const endAt = useRef(end)
  const moveEnd = (t: number) => {
    endAt.current = t
    setEnd(t)
  }
  const [now, setNow] = useState(Date.now())
  const doneRef = useRef(onDone)
  doneRef.current = onDone
  const finished = useRef(false)
  const goSince = useRef<number | null>(null)

  // Apply the device's countdown_left when we drift by a whole second or more.
  useEffect(() => {
    if (correction === null || correction === undefined) return
    const localLeft = Math.ceil((endAt.current - Date.now()) / 1000)
    if (Math.abs(localLeft - correction) >= 1) moveEnd(Date.now() + (correction - 0.5) * 1000)
  }, [correction])

  useEffect(() => {
    if (running && endAt.current > Date.now()) moveEnd(Date.now())
  }, [running])

  useEffect(() => {
    const id = setInterval(() => {
      const t = Date.now()
      setNow(t)
      if (t >= endAt.current) {
        if (goSince.current === null) goSince.current = t
        if (!finished.current && t - goSince.current >= GO_SHOW_MS) {
          finished.current = true
          doneRef.current()
        }
      }
    }, 100)
    return () => clearInterval(id)
  }, [])

  const left = Math.ceil((end - Math.max(now, Date.now())) / 1000)
  const go = left <= 0
  return (
    <div className="kiosk fixed inset-0 z-40 flex flex-col items-center justify-center bg-ink-900/95 px-4 text-center" data-testid="countdown">
      {driver && <div className="mb-6 text-2xl font-bold uppercase tracking-widest text-cyan sm:text-4xl">Get ready, {driver}</div>}
      <div
        key={go ? 'go' : left}
        className={`animate-pop font-black tabular leading-none ${go ? 'text-[7rem] text-green-400 sm:text-[14rem]' : 'text-[10rem] text-brand sm:text-[18rem]'}`}
        aria-live="assertive"
        data-testid="countdown-value"
      >
        {go ? 'GO!' : left}
      </div>
      {attempt && maxAttempts && (
        <div className="mt-8 text-xl font-semibold uppercase tracking-widest text-slate-400 sm:text-3xl">
          Attempt {attempt} of {maxAttempts}
        </div>
      )}
    </div>
  )
}
