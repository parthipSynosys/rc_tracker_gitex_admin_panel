import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { downloadFile } from '../lib/api'
import { fmtDateTime, fmtScore, fmtTime } from '../lib/format'
import type { Current, LiveMessage, LiveStatus } from '../lib/types'
import { useLiveSocket } from '../lib/useLiveSocket'
import { useAuth } from './auth'
import { ErrorNote, Pager, useConfirm } from './ui'

type Overview = {
  device: {
    device_id: string
    online: boolean
    last_status_at: string | null
    last_poll_at: string | null
    state: string | null
    sensor_connected: boolean | null
    camera_ok: boolean | null
    clock: string | null
  }
  kiosk_open: boolean
  event_name: string
  current: Current | null
  today: { players: number; attempts: number; failed_starts: number; avg_score: number | null; best_score: number | null }
}

type Tone = 'green' | 'red' | 'amber' | 'blue' | 'cyan' | 'dim'

const TONE: Record<Tone, { pill: string; dot: string; text: string }> = {
  green: { pill: 'bg-green-400/15 text-green-400 ring-green-400/30', dot: 'bg-green-400', text: 'text-green-400' },
  red: { pill: 'bg-red-400/15 text-red-400 ring-red-400/30', dot: 'bg-red-400', text: 'text-red-400' },
  amber: { pill: 'bg-amber-300/15 text-amber-300 ring-amber-300/30', dot: 'bg-amber-300', text: 'text-amber-300' },
  blue: { pill: 'bg-brand/15 text-brand ring-brand/30', dot: 'bg-brand', text: 'text-brand' },
  cyan: { pill: 'bg-cyan/15 text-cyan ring-cyan/30', dot: 'bg-cyan', text: 'text-cyan' },
  dim: { pill: 'bg-slate-500/15 text-slate-400 ring-slate-500/30', dot: 'bg-slate-500', text: 'text-slate-400' },
}

/** Track state -> colour, same meaning as the track screen. */
function stateTone(state: string | null | undefined): Tone {
  switch (state) {
    case 'RUNNING':
      return 'blue'
    case 'COUNTDOWN':
      return 'amber'
    case 'OVERTIME':
      return 'red'
    case 'FINISHED':
      return 'green'
    default:
      return 'dim'
  }
}

function Pill({ tone, children, pulse = false }: { tone: Tone; children: React.ReactNode; pulse?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-semibold uppercase tracking-wider ring-1 ${TONE[tone].pill}`}>
      <span className={`h-2 w-2 rounded-full ${TONE[tone].dot} ${pulse ? 'animate-pulse' : ''}`} />
      {children}
    </span>
  )
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-400">{children}</div>
}

/** One line of the track health list: dot, name, status word. */
function Health({ ok, label }: { ok: boolean | null | undefined; label: string }) {
  const tone: Tone = ok === null || ok === undefined ? 'dim' : ok ? 'green' : 'red'
  const word = ok === null || ok === undefined ? 'Unknown' : ok ? 'OK' : 'Not connected'
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl bg-ink-950 px-4 py-3">
      <span className="flex items-center gap-3">
        <span className={`h-2.5 w-2.5 rounded-full ${TONE[tone].dot}`} />
        {label}
      </span>
      <span className={`text-sm font-semibold ${TONE[tone].text}`}>{word}</span>
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: React.ReactNode; tone?: Tone }) {
  return (
    <div className="flex flex-col justify-between rounded-xl bg-ink-950 p-4">
      <Label>{label}</Label>
      <div className={`mt-2 text-3xl font-black tabular ${tone ? TONE[tone].text : ''}`}>{value}</div>
    </div>
  )
}

function EventCount({ label, count, tone }: { label: string; count: number; tone: Tone }) {
  return (
    <div className="min-w-0 rounded-xl bg-ink-950 p-3 sm:p-4">
      <div className="flex min-w-0 items-center gap-2">
        <span className={`hidden h-2.5 w-2.5 flex-none rounded-full sm:block ${TONE[tone].dot}`} />
        <span className="truncate text-xs font-semibold uppercase tracking-wide text-slate-400 sm:tracking-[0.18em]">{label}</span>
      </div>
      <div className={`mt-2 text-3xl font-black tabular ${count ? TONE[tone].text : 'text-slate-500'}`}>{count}</div>
    </div>
  )
}

type FeedItem = { id: number; time: string; text: string; tone: Tone }

/** Turns a live message into one readable feed line (null = not worth showing). */
function feedLine(m: LiveMessage): Omit<FeedItem, 'id' | 'time'> | null {
  switch (m.type) {
    case 'device':
      return m.online ? { text: 'Track online', tone: 'green' } : { text: 'Track OFFLINE', tone: 'red' }
    case 'session': {
      const who = m.driver ? ` · ${m.driver}` : ''
      const why = m.reason ? ` (${m.reason})` : ''
      return { text: `Session ${m.event}${who}${why}`, tone: m.event === 'failed' || m.event === 'abandoned' ? 'amber' : 'blue' }
    }
    case 'result':
      return { text: `Result · ${m.driver} · score ${fmtScore(m.score_total)}`, tone: 'green' }
    case 'leaderboard':
      return { text: 'Leaderboard updated', tone: 'cyan' }
    case 'kiosk':
      return { text: 'Kiosk settings changed', tone: 'dim' }
    default:
      return null
  }
}

let feedId = 0

export function LivePage() {
  const { call, token } = useAuth()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [live, setLive] = useState<LiveStatus | null>(null)
  const [feed, setFeed] = useState<FeedItem[]>([])
  const ov = useQuery({ queryKey: ['overview'], queryFn: () => call<Overview>('/api/admin/overview'), refetchInterval: 3000 })

  const connected = useLiveSocket(token ? `/ws/admin?token=${encodeURIComponent(token)}` : null, (m: LiveMessage) => {
    if (m.type === 'status') {
      setLive(m)
      return
    }
    if (m.type === 'device' && !m.online) setLive(null)
    const line = feedLine(m)
    if (line) {
      setFeed((f) => [{ id: ++feedId, time: new Date().toLocaleTimeString(), ...line }, ...f].slice(0, 30))
      qc.invalidateQueries({ queryKey: ['overview'] })
    }
  })

  const close = useMutation({
    mutationFn: (sid: string) => call(`/api/admin/sessions/${sid}/close`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['overview'] }),
  })

  const o = ov.data
  const cur = o?.current
  const liveForCur = live && cur && live.session_id === cur.session_id ? live : null
  const d = o?.device
  const trackState = live?.state ?? d?.state ?? null
  const curState = liveForCur?.state ?? cur?.state ?? null
  const events = liveForCur?.events ?? cur?.events
  const noSensor = (liveForCur?.sensor_connected ?? cur?.sensor_connected) === false

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Label>Live</Label>
          <h1 className="mt-1 text-2xl font-black sm:text-3xl">{o?.event_name ?? 'Driver Behaviour Test'}</h1>
        </div>
        <Pill tone={connected ? 'green' : 'amber'} pulse={connected}>
          {connected ? 'Live feed' : 'Reconnecting'}
        </Pill>
      </div>
      <ErrorNote error={ov.error} />

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Left: current driver + today */}
        <div className="space-y-6 lg:col-span-2">
          <section className="card p-5 sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <Label>Current driver</Label>
              {cur && <Pill tone={stateTone(curState)}>{curState ?? '—'}</Pill>}
            </div>

            {cur ? (
              <div className="mt-4 space-y-5">
                <div>
                  <div className="text-3xl font-black sm:text-4xl">{cur.name ?? cur.driver ?? 'Local game'}</div>
                  <div className="mt-2 flex flex-wrap gap-2 text-sm">
                    {cur.attempt ? (
                      <span className="rounded-full bg-cyan/15 px-3 py-1 font-semibold text-cyan">
                        Attempt {cur.attempt} of {cur.max_attempts}
                      </span>
                    ) : (
                      <span className="rounded-full bg-slate-500/15 px-3 py-1 text-slate-400">Started on the track, not stored</span>
                    )}
                    {cur.phone && <span className="rounded-full bg-ink-950 px-3 py-1 tabular text-slate-300">{cur.phone}</span>}
                  </div>
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="rounded-xl bg-ink-950 p-5">
                    <Label>Clock</Label>
                    <div className={`mt-2 text-5xl font-black tabular ${curState === 'OVERTIME' ? 'text-red-400' : ''}`}>
                      {liveForCur?.clock ?? cur.clock ?? '—'}
                    </div>
                  </div>
                  <div className="rounded-xl bg-ink-950 p-5">
                    <Label>Live score</Label>
                    <div className="mt-2 text-5xl font-black tabular text-brand">
                      {noSensor ? '--' : fmtScore(liveForCur?.live_score ?? cur.live_score)}
                    </div>
                    {noSensor && <div className="mt-1 text-sm text-amber-300">Motion sensor not connected</div>}
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 sm:gap-4">
                  <EventCount label="Brake" count={events?.BRAKE ?? 0} tone="red" />
                  <EventCount label="Accel" count={events?.ACCEL ?? 0} tone="blue" />
                  <EventCount label="Corner" count={events?.CORNER ?? 0} tone="amber" />
                </div>

                {cur.session_id && (
                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-ink-600 pt-4">
                    <span className="text-sm text-slate-400">Track stuck? Close the session. The attempt stays used.</span>
                    <button
                      className="btn border border-red-400/40 bg-red-400/10 text-red-400 hover:bg-red-400/20"
                      onClick={async () => {
                        if (
                          await confirm({
                            title: 'Close this session?',
                            message: 'Use only if the track is stuck. The attempt stays used and no score is stored.',
                            confirmLabel: 'Close session',
                            danger: true,
                          })
                        )
                          close.mutate(cur.session_id!)
                      }}
                    >
                      Close stuck session
                    </button>
                  </div>
                )}
                <ErrorNote error={close.error} />
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center py-12 text-center">
                <div className={`grid h-16 w-16 place-items-center rounded-full ${d?.online ? 'bg-green-400/15' : 'bg-red-400/15'}`}>
                  <span className={`h-5 w-5 rounded-full ${d?.online ? 'bg-green-400' : 'bg-red-400'}`} />
                </div>
                <div className="mt-4 text-2xl font-bold">{d?.online ? 'Track is free' : 'Track is offline'}</div>
                <div className="mt-1 text-slate-400">
                  {d?.online ? 'Waiting for the next driver to register on the kiosk.' : 'Start monitor.py on the track laptop.'}
                </div>
              </div>
            )}
          </section>

          <section className="card p-5 sm:p-6">
            <Label>Today</Label>
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 xl:grid-cols-5">
              <Stat label="Players" value={o?.today.players ?? '—'} />
              <Stat label="Attempts" value={o?.today.attempts ?? '—'} />
              <Stat label="Avg score" value={o?.today.avg_score != null ? fmtScore(o.today.avg_score) : '—'} />
              <Stat label="Best" value={o?.today.best_score != null ? fmtScore(o.today.best_score) : '—'} tone="green" />
              <Stat label="Failed starts" value={o?.today.failed_starts ?? '—'} tone={o?.today.failed_starts ? 'amber' : undefined} />
            </div>
          </section>
        </div>

        {/* Right: track health + feed */}
        <div className="space-y-6">
          <section className="card p-5 sm:p-6">
            <div className="flex items-center justify-between gap-3">
              <Label>Track {d?.device_id ? `· ${d.device_id}` : ''}</Label>
              <Pill tone={d?.online ? 'green' : 'red'} pulse={!!d?.online}>
                {d?.online ? 'Online' : 'Offline'}
              </Pill>
            </div>
            <div className="mt-4 space-y-2">
              <Health ok={live?.sensor_connected ?? d?.sensor_connected} label="Motion sensor" />
              <Health ok={live?.camera_ok ?? d?.camera_ok} label="Camera" />
              <div className="flex items-center justify-between gap-3 rounded-xl bg-ink-950 px-4 py-3">
                <span>State</span>
                <span className={`text-sm font-semibold ${TONE[stateTone(trackState)].text}`}>{trackState ?? '—'}</span>
              </div>
            </div>
            <div className="mt-4 space-y-1 text-xs text-slate-500">
              <div>Last status: {fmtDateTime(d?.last_status_at)}</div>
              <div>Last poll: {fmtDateTime(d?.last_poll_at)}</div>
            </div>
          </section>

          <section className="card p-5 sm:p-6">
            <Label>Event log</Label>
            {feed.length === 0 ? (
              <div className="mt-4 rounded-xl bg-ink-950 px-4 py-6 text-center text-sm text-slate-500">Waiting for events…</div>
            ) : (
              <ul className="mt-4 max-h-96 space-y-1 overflow-y-auto">
                {feed.map((f) => (
                  <li key={f.id} className="flex items-start gap-3 rounded-lg px-2 py-1.5 text-sm hover:bg-ink-950">
                    <span className={`mt-1.5 h-2 w-2 flex-none rounded-full ${TONE[f.tone].dot}`} />
                    <span className="min-w-0 flex-1 break-words">{f.text}</span>
                    <span className="flex-none tabular text-xs text-slate-500">{f.time}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}

type AdminLbEntry = {
  rank: number
  name: string
  phone: string
  best_score: number
  best_time_s: number | null
  achieved_at: string | null
  player_id: number
}

export function LeaderboardPage() {
  const { call } = useAuth()
  const q = useQuery({ queryKey: ['admin-lb'], queryFn: () => call<AdminLbEntry[]>('/api/admin/leaderboard?limit=200'), refetchInterval: 10000 })
  return (
    <div>
      <h1 className="mb-4 text-2xl font-bold">Leaderboard</h1>
      <ErrorNote error={q.error} />
      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead>
            <tr>
              <th className="th">#</th>
              <th className="th">Name</th>
              <th className="th">Phone</th>
              <th className="th text-right">Best score</th>
              <th className="th text-right">Time</th>
              <th className="th">Achieved</th>
            </tr>
          </thead>
          <tbody>
            {(q.data ?? []).map((e) => (
              <tr key={e.player_id} className="border-t border-ink-700">
                <td className="td font-bold">{e.rank}</td>
                <td className="td">{e.name}</td>
                <td className="td tabular">{e.phone}</td>
                <td className="td text-right font-bold tabular">{fmtScore(e.best_score)}</td>
                <td className="td text-right tabular">{fmtTime(e.best_time_s)}</td>
                <td className="td">{fmtDateTime(e.achieved_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

type EventSettings = {
  max_attempts: number
  countdown_s: number
  event_name: string
  default_phone_region: string
  leaderboard_size: number
  kiosk_open: boolean
  result_screen_s: number
}

export function SettingsPage() {
  const { call, user } = useAuth()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const q = useQuery({ queryKey: ['settings'], queryFn: () => call<EventSettings>('/api/admin/settings') })
  const [form, setForm] = useState<EventSettings | null>(null)
  useEffect(() => {
    if (q.data) setForm(q.data)
  }, [q.data])
  const save = useMutation({
    mutationFn: (body: EventSettings) => call<EventSettings>('/api/admin/settings', { method: 'PUT', body }),
    onSuccess: (d) => {
      qc.setQueryData(['settings'], d)
      qc.invalidateQueries({ queryKey: ['overview'] })
    },
  })
  const ro = user?.role !== 'admin'
  if (!form) return <div className="text-slate-400">Loading…</div>
  const num = (k: keyof EventSettings, label: string, min: number, max: number) => (
    <label className="block">
      <span className="text-sm text-slate-400">{label}</span>
      <input
        className="input"
        type="number"
        min={min}
        max={max}
        disabled={ro}
        value={form[k] as number}
        onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })}
      />
    </label>
  )
  return (
    <div className="max-w-xl space-y-4">
      <h1 className="text-2xl font-bold">Settings</h1>
      {ro && <div className="text-sm text-amber-300">Read only: only admins can change settings.</div>}
      <form
        className="card space-y-4"
        onSubmit={async (e) => {
          e.preventDefault()
          if (q.data && form.max_attempts < q.data.max_attempts) {
            const ok = await confirm({
              title: 'Lower the attempt limit?',
              message: 'Players who already used more attempts will simply have none left. Stored scores are not changed.',
              confirmLabel: 'Save',
            })
            if (!ok) return
          }
          save.mutate(form)
        }}
      >
        <label className="block">
          <span className="text-sm text-slate-400">Event name</span>
          <input className="input" disabled={ro} value={form.event_name} maxLength={80} onChange={(e) => setForm({ ...form, event_name: e.target.value })} />
        </label>
        {num('max_attempts', 'Attempts per player', 1, 50)}
        {num('countdown_s', 'Countdown (s)', 1, 30)}
        {num('leaderboard_size', 'Leaderboard size on kiosk', 1, 100)}
        {num('result_screen_s', 'Result screen (s)', 5, 300)}
        <label className="block">
          <span className="text-sm text-slate-400">Default phone region (ISO code)</span>
          <input
            className="input uppercase"
            disabled={ro}
            maxLength={2}
            value={form.default_phone_region}
            onChange={(e) => setForm({ ...form, default_phone_region: e.target.value.toUpperCase() })}
          />
        </label>
        <label className="flex items-center gap-3">
          <input type="checkbox" className="h-5 w-5 accent-brand" disabled={ro} checked={form.kiosk_open} onChange={(e) => setForm({ ...form, kiosk_open: e.target.checked })} />
          Kiosk open
        </label>
        <ErrorNote error={save.error} />
        {save.isSuccess && <div className="text-sm text-green-400">Saved.</div>}
        {!ro && (
          <button className="btn-primary" disabled={save.isPending}>
            Save settings
          </button>
        )}
      </form>
    </div>
  )
}

export function ExportPage() {
  const { token } = useAuth()
  const [err, setErr] = useState<unknown>(null)
  const dl = (path: string, name: string) => {
    setErr(null)
    downloadFile(path, token!, name).catch(setErr)
  }
  return (
    <div className="max-w-xl space-y-4">
      <h1 className="text-2xl font-bold">Export</h1>
      <p className="text-slate-400">CSV files contain personal data (names, full phone numbers). Every export is recorded in the audit log.</p>
      <div className="card flex flex-col gap-3">
        <button className="btn-primary" onClick={() => dl('/api/admin/export/players.csv', 'players.csv')}>
          Download players.csv
        </button>
        <button className="btn-primary" onClick={() => dl('/api/admin/export/sessions.csv', 'sessions.csv')}>
          Download sessions.csv (score categories as columns)
        </button>
      </div>
      <ErrorNote error={err} />
    </div>
  )
}

type Audit = {
  items: { id: number; created_at: string; admin_email: string; action: string; target_type: string | null; target_id: string | null; details: unknown; ip: string | null }[]
  total: number
}

export function AuditPage() {
  const { call } = useAuth()
  const [page, setPage] = useState(1)
  const q = useQuery({ queryKey: ['audit', page], queryFn: () => call<Audit>(`/api/admin/audit?page=${page}&page_size=100`) })
  return (
    <div>
      <h1 className="mb-4 text-2xl font-bold">Audit log</h1>
      <ErrorNote error={q.error} />
      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead>
            <tr>
              <th className="th">When</th>
              <th className="th">Who</th>
              <th className="th">Action</th>
              <th className="th">Target</th>
              <th className="th">Details</th>
              <th className="th">IP</th>
            </tr>
          </thead>
          <tbody>
            {(q.data?.items ?? []).map((a) => (
              <tr key={a.id} className="border-t border-ink-700">
                <td className="td whitespace-nowrap">{fmtDateTime(a.created_at)}</td>
                <td className="td">{a.admin_email}</td>
                <td className="td font-mono">{a.action}</td>
                <td className="td">{a.target_type ? `${a.target_type} ${a.target_id ?? ''}` : ''}</td>
                <td className="td max-w-md truncate font-mono text-xs text-slate-400">{a.details ? JSON.stringify(a.details) : ''}</td>
                <td className="td text-xs text-slate-400">{a.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={page} pageSize={100} total={q.data?.total ?? 0} onPage={setPage} />
    </div>
  )
}

type Staff = { id: number; email: string; role: 'admin' | 'operator'; is_active: boolean; last_login_at: string | null }

export function UsersPage() {
  const { call, user } = useAuth()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const q = useQuery({ queryKey: ['users'], queryFn: () => call<Staff[]>('/api/admin/users') })
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<'operator' | 'admin'>('operator')
  const create = useMutation({
    mutationFn: () => call('/api/admin/users', { method: 'POST', body: { email, password, role } }),
    onSuccess: () => {
      setEmail('')
      setPassword('')
      qc.invalidateQueries({ queryKey: ['users'] })
    },
  })
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<Staff> }) => call(`/api/admin/users/${id}`, { method: 'PATCH', body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['users'] }),
  })
  return (
    <div className="max-w-3xl space-y-4">
      <h1 className="text-2xl font-bold">Staff accounts</h1>
      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead>
            <tr>
              <th className="th">Email</th>
              <th className="th">Role</th>
              <th className="th">Active</th>
              <th className="th">Last login</th>
              <th className="th" />
            </tr>
          </thead>
          <tbody>
            {(q.data ?? []).map((u) => (
              <tr key={u.id} className="border-t border-ink-700">
                <td className="td">{u.email}</td>
                <td className="td">{u.role}</td>
                <td className="td">{u.is_active ? 'yes' : 'no'}</td>
                <td className="td">{fmtDateTime(u.last_login_at)}</td>
                <td className="td text-right">
                  {u.id !== user?.id && (
                    <button
                      className="btn-ghost text-xs"
                      onClick={async () => {
                        const ok = await confirm({
                          title: u.is_active ? `Deactivate ${u.email}?` : `Reactivate ${u.email}?`,
                          danger: u.is_active,
                          confirmLabel: u.is_active ? 'Deactivate' : 'Reactivate',
                        })
                        if (ok) update.mutate({ id: u.id, body: { is_active: !u.is_active } })
                      }}
                    >
                      {u.is_active ? 'Deactivate' : 'Reactivate'}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form
        className="card grid gap-3 md:grid-cols-4"
        onSubmit={(e) => {
          e.preventDefault()
          create.mutate()
        }}
      >
        <input className="input md:col-span-2" placeholder="username or email" type="text" value={email} onChange={(e) => setEmail(e.target.value)} />
        <input className="input" placeholder="password (8+)" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <select className="input" value={role} onChange={(e) => setRole(e.target.value as 'operator' | 'admin')}>
          <option value="operator">operator</option>
          <option value="admin">admin</option>
        </select>
        <button className="btn-primary md:col-span-4" disabled={!email || password.length < 8 || create.isPending}>
          Add staff account
        </button>
        <div className="md:col-span-4">
          <ErrorNote error={create.error ?? update.error} />
        </div>
      </form>
    </div>
  )
}
