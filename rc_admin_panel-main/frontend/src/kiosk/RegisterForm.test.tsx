import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { phoneLooksComplete, RegisterForm, validName } from './RegisterForm'

type Route = (url: string, init?: RequestInit) => { status: number; body: unknown }

function mockFetch(route: Route) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const { status, body } = route(url, init)
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

async function fill(name = 'Aisha Khan', phone = '050 123 4567') {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Name'), name)
  await user.type(screen.getByLabelText('Mobile number'), phone)
  return user
}

describe('RegisterForm', () => {
  beforeEach(() => vi.unstubAllGlobals())
  afterEach(() => vi.unstubAllGlobals())

  it('validates names and phones locally', () => {
    expect(validName('Aisha')).toBe(true)
    expect(validName('عائشة')).toBe(true)
    expect(validName('A')).toBe(true)
    expect(validName('Bob 2')).toBe(true)
    expect(validName('   ')).toBe(false)
    expect(validName('x'.repeat(41))).toBe(false)
    expect(phoneLooksComplete('050 123 4567')).toBe(true)
    expect(phoneLooksComplete('1234')).toBe(true)
    expect(phoneLooksComplete('123')).toBe(false)
  })

  it('shows chances left and only enables Submit when everything is valid', async () => {
    mockFetch(() => ({ status: 200, body: { attempts_left: 2, max_attempts: 3 } }))
    render(<RegisterForm onStarted={() => {}} onCancel={() => {}} checkDelayMs={0} />)
    const submit = screen.getByRole('button', { name: 'Submit' })
    expect(submit).toBeDisabled()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Name'), 'Aisha Khan')
    expect(submit).toBeDisabled() // phone missing
    await user.type(screen.getByLabelText('Mobile number'), '0501234567')
    expect(await screen.findByText('You have 2 of 3 chances left')).toBeInTheDocument()
    expect(submit).toBeEnabled()
    expect(screen.queryByLabelText('Consent')).not.toBeInTheDocument()
  })

  it('disables Submit when no chances are left', async () => {
    mockFetch(() => ({ status: 200, body: { attempts_left: 0, max_attempts: 3 } }))
    render(<RegisterForm onStarted={() => {}} onCancel={() => {}} checkDelayMs={0} />)
    await fill()
    expect(await screen.findByText('No chances left')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled()
  })

  it('shows a friendly message for each error code', async () => {
    mockFetch((url) =>
      url.endsWith('/check')
        ? { status: 200, body: { attempts_left: 3, max_attempts: 3 } }
        : { status: 409, body: { code: 'TRACK_BUSY', message: 'busy' } },
    )
    const onStarted = vi.fn()
    render(<RegisterForm onStarted={onStarted} onCancel={() => {}} checkDelayMs={0} />)
    const user = await fill()
    await screen.findByText('You have 3 of 3 chances left')
    await user.click(screen.getByRole('button', { name: 'Submit' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Someone is driving right now')
    expect(onStarted).not.toHaveBeenCalled()
  })

  it('shows a phone error from the server', async () => {
    mockFetch(() => ({ status: 422, body: { code: 'INVALID_PHONE', message: 'bad' } }))
    render(<RegisterForm onStarted={() => {}} onCancel={() => {}} checkDelayMs={0} />)
    await fill('Aisha', '1234567890')
    expect(await screen.findByText('Please enter your phone number.')).toBeInTheDocument()
  })

  it('submits name + phone + consent and reports the started session', async () => {
    const fetchFn = mockFetch((url) =>
      url.endsWith('/check')
        ? { status: 200, body: { attempts_left: 3, max_attempts: 3 } }
        : { status: 201, body: { session_id: 's1', attempt: 1, max_attempts: 3, attempts_left_after: 2, countdown_s: 6 } },
    )
    const onStarted = vi.fn()
    render(<RegisterForm onStarted={onStarted} onCancel={() => {}} checkDelayMs={0} />)
    const user = await fill('  Aisha Khan ')
    await screen.findByText('You have 3 of 3 chances left')
    await user.click(screen.getByRole('button', { name: 'Submit' }))
    await waitFor(() => expect(onStarted).toHaveBeenCalledTimes(1))
    expect(onStarted.mock.calls[0][0].session_id).toBe('s1')
    const post = fetchFn.mock.calls.find(([u]) => String(u) === '/api/sessions')!
    expect(JSON.parse(String(post[1]!.body))).toEqual({ name: 'Aisha Khan', phone: '050 123 4567', consent: true })
  })

  describe('returning player (same phone)', () => {
    const results = (left: number) => ({
      attempts: [
        { attempt: 1, score_total: 64, score_available: 100, elapsed_s: 30.1, end_reason: 'finish' },
        { attempt: 2, score_total: 81, score_available: 100, elapsed_s: 29.5, end_reason: 'finish' },
      ],
      best_score: 81, best_attempt: 2, rank: 2, attempts_left: left, max_attempts: 3,
    })

    it('offers their earlier results, without opening them on its own', async () => {
      const fetchFn = mockFetch((url) =>
        url.endsWith('/check')
          ? { status: 200, body: { attempts_left: 1, max_attempts: 3 } }
          : { status: 200, body: results(1) },
      )
      render(<RegisterForm onStarted={() => {}} checkDelayMs={0} />)
      const user = await fill()
      await user.click(await screen.findByRole('button', { name: 'See your results' }))
      const popup = screen.getByRole('dialog', { name: 'Your results' })
      expect(within(popup).getByTestId('best-score')).toHaveTextContent('81/100')
      expect(within(popup).getByTestId('attempt-1')).toHaveTextContent('64/100')
      expect(within(popup).getByTestId('attempt-2')).toHaveTextContent('Best')
      expect(within(popup).getByText('1 of 3 chances left')).toBeInTheDocument()
      const posts = fetchFn.mock.calls.filter(([u]) => String(u) === '/api/players/results')
      expect(JSON.parse(String(posts.at(-1)![1]!.body))).toEqual({ phone: '050 123 4567' }) // the full number
      await user.click(within(popup).getByRole('button', { name: 'Close' }))
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Submit' })).toBeEnabled() // can still play
    })

    it('shows the results right away when no chances are left', async () => {
      mockFetch((url) =>
        url.endsWith('/check')
          ? { status: 200, body: { attempts_left: 0, max_attempts: 3 } }
          : { status: 200, body: results(0) },
      )
      render(<RegisterForm onStarted={() => {}} checkDelayMs={0} />)
      await fill()
      const popup = await screen.findByRole('dialog', { name: 'Your results' })
      expect(within(popup).getByText('All chances used. Thanks for playing!')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled()
    })

    it('asks for nothing extra for a new number', async () => {
      const fetchFn = mockFetch(() => ({ status: 200, body: { attempts_left: 3, max_attempts: 3 } }))
      render(<RegisterForm onStarted={() => {}} checkDelayMs={0} />)
      await fill()
      await screen.findByText('You have 3 of 3 chances left')
      expect(screen.queryByRole('button', { name: 'See your results' })).not.toBeInTheDocument()
      expect(fetchFn.mock.calls.some(([u]) => String(u) === '/api/players/results')).toBe(false)
    })
  })
})
