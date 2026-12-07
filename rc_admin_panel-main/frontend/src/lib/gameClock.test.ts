import { describe, expect, it } from 'vitest'
import { DurationEstimator, fmtRemaining, parseClock } from './gameClock'

// Same rule as monitor.py GameTimer.clock (remaining rounded up, overtime = completed seconds)
function deviceClock(duration: number, elapsed: number): string {
  const r = duration - elapsed
  if (r > 0) {
    const s = Math.ceil(r - 1e-9)
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
  }
  const o = Math.floor(-r + 1e-9)
  return o >= 1 ? `-${Math.floor(o / 60)}:${String(o % 60).padStart(2, '0')}` : '0:00'
}

describe('gameClock', () => {
  it('parses device clock strings', () => {
    expect(parseClock('0:25')).toBe(25)
    expect(parseClock('1:05')).toBe(65)
    expect(parseClock('-0:04')).toBe(-4)
    expect(parseClock('0:00')).toBe(0)
    expect(parseClock('abc')).toBeNull()
  })

  it('formats like the track screen', () => {
    expect(fmtRemaining(24.214)).toEqual(['00:24', '.214'])
    expect(fmtRemaining(36.897)).toEqual(['00:36', '.897'])
    expect(fmtRemaining(-4.12)).toEqual(['-00:04', '.120'])
    expect(fmtRemaining(65.0)).toEqual(['01:05', '.000'])
  })

  it('recovers the 30 s game length from the first heartbeat', () => {
    const e = new DurationEstimator()
    e.add(0.3, deviceClock(30, 0.3))
    expect(e.estimate()).toBe(30)
  })

  it('converges on the exact game length over heartbeats (also non-integer and in overtime)', () => {
    for (const duration of [30, 45, 30.5]) {
      const e = new DurationEstimator()
      for (let t = 0.2; t < duration + 6; t += 0.5) {
        const elapsed = Math.round(t * 10) / 10 // device sends 0.1 s precision
        e.add(elapsed, deviceClock(duration, t))
      }
      expect(Math.abs(e.estimate()! - duration)).toBeLessThanOrEqual(0.06)
    }
  })

  it('starts over when a new game has a different length', () => {
    const e = new DurationEstimator()
    for (let t = 0.2; t < 5; t += 0.5) e.add(t, deviceClock(30, t))
    for (let t = 0.2; t < 5; t += 0.5) e.add(t, deviceClock(60, t))
    expect(e.estimate()).toBe(60)
  })
})
