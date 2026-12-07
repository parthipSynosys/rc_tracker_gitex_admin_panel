/**
 * Game timer that matches the track screen (monitor.py).
 *
 * The device sends, every 0.5 s:  elapsed_s (0.1 s precision) and clock = time remaining rounded UP
 * to whole seconds ("0:25"), or "-0:04" in overtime (completed seconds). The track itself shows
 * "00:24.214". We recover the game length from those samples, then count down locally with
 * milliseconds between heartbeats, so both screens show the same time.
 */

/** "0:25" -> 25, "-0:04" -> -4, "0:00" -> 0, anything else -> null */
export function parseClock(clock: string | null | undefined): number | null {
  if (!clock) return null
  const m = /^(-?)(\d+):(\d{2})$/.exec(clock.trim())
  if (!m) return null
  const v = Number(m[2]) * 60 + Number(m[3])
  return m[1] ? -v : v
}

const ELAPSED_TOL = 0.051 // elapsed_s is rounded to 0.1 s

/** Narrows the possible game length (seconds) from (elapsed_s, clock) samples. */
export class DurationEstimator {
  lo = -Infinity
  hi = Infinity

  add(elapsed: number | null | undefined, clock: string | null | undefined): void {
    const c = parseClock(clock)
    if (c === null || elapsed === null || elapsed === undefined) return
    let lo: number
    let hi: number
    if (c > 0) {
      // c = ceil(D - e)  ->  c - 1 < D - e <= c
      lo = c - 1 + elapsed
      hi = c + elapsed
    } else {
      // overtime: o = floor(e - D) (c = -o, "0:00" is o = 0)  ->  o <= e - D < o + 1
      const o = -c
      lo = elapsed - o - 1
      hi = elapsed - o
    }
    lo -= ELAPSED_TOL
    hi += ELAPSED_TOL
    const nlo = Math.max(this.lo, lo)
    const nhi = Math.min(this.hi, hi)
    if (nlo > nhi) {
      // Inconsistent (new game / changed GAME_TIME_S): start over from this sample.
      this.lo = lo
      this.hi = hi
    } else {
      this.lo = nlo
      this.hi = nhi
    }
  }

  /** Best estimate of the game length, or null without samples. Snaps to whole seconds when possible. */
  estimate(): number | null {
    if (!Number.isFinite(this.lo) || !Number.isFinite(this.hi)) return null
    const mid = (this.lo + this.hi) / 2
    const n = Math.round(mid)
    if (n >= this.lo && n <= this.hi) return n
    return mid
  }
}

/** Same as the track: 24.214 -> ["00:24", ".214"], -4.12 -> ["-00:04", ".120"] */
export function fmtRemaining(r: number): [string, string] {
  const sign = r < 0 ? '-' : ''
  let ms = Math.round(Math.abs(r) * 1000)
  const m = Math.floor(ms / 60000)
  ms -= m * 60000
  const s = Math.floor(ms / 1000)
  ms -= s * 1000
  return [`${sign}${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`, `.${String(ms).padStart(3, '0')}`]
}
