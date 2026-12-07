import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Countdown, GO_SHOW_MS } from './Countdown'

const value = () => screen.getByTestId('countdown-value').textContent

describe('Countdown', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('counts 6 -> 1 -> GO! and calls onDone once', () => {
    const onDone = vi.fn()
    render(<Countdown seconds={6} correction={null} attempt={2} maxAttempts={3} onDone={onDone} />)
    expect(value()).toBe('6')
    expect(screen.getByText('Attempt 2 of 3')).toBeInTheDocument()
    const seen: string[] = [value()!]
    for (let i = 0; i < 6; i++) {
      act(() => vi.advanceTimersByTime(1000))
      seen.push(value()!)
    }
    expect(seen).toEqual(['6', '5', '4', '3', '2', '1', 'GO!'])
    expect(onDone).not.toHaveBeenCalled()
    act(() => vi.advanceTimersByTime(GO_SHOW_MS + 100))
    expect(onDone).toHaveBeenCalledTimes(1)
    act(() => vi.advanceTimersByTime(3000))
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it('is corrected by countdown_left from the device', () => {
    const onDone = vi.fn()
    const { rerender } = render(<Countdown seconds={6} correction={null} onDone={onDone} />)
    expect(value()).toBe('6')
    // Device says only 3 seconds are left (e.g. the 201 arrived late)
    rerender(<Countdown seconds={6} correction={3} onDone={onDone} />)
    expect(value()).toBe('3')
    act(() => vi.advanceTimersByTime(2600))
    expect(value()).toBe('GO!')
  })

  it('ignores corrections that agree with the local clock', () => {
    const { rerender } = render(<Countdown seconds={6} correction={null} onDone={() => {}} />)
    act(() => vi.advanceTimersByTime(1200))
    expect(value()).toBe('5')
    rerender(<Countdown seconds={6} correction={5} onDone={() => {}} />)
    act(() => vi.advanceTimersByTime(700))
    expect(value()).toBe('5')
  })

  it('jumps to GO! when the device reports RUNNING', () => {
    const onDone = vi.fn()
    const { rerender } = render(<Countdown seconds={6} correction={null} onDone={onDone} />)
    rerender(<Countdown seconds={6} correction={null} running onDone={onDone} />)
    expect(value()).toBe('GO!')
    act(() => vi.advanceTimersByTime(GO_SHOW_MS + 200))
    expect(onDone).toHaveBeenCalledTimes(1)
  })
})
