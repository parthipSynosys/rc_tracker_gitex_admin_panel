import { useEffect, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { fmtDateTime, fmtScore, fmtTime } from '../lib/format'
import type { Category } from '../lib/types'
import { useAuth } from './auth'
import { Drawer, ErrorNote, Pager, StatusBadge, useConfirm } from './ui'

type PlayerRow = {
  id: number
  name: string
  phone: string
  attempts_used: number
  attempts_allowed: number
  best_score: number | null
  last_played: string | null
  created_at: string
}

type SessionRow = {
  id: string
  player_id: number
  player_name: string
  phone: string
  attempt_no: number
  status: string
  created_at: string
  started_at: string | null
  ended_at: string | null
  end_reason: string | null
  elapsed_s: number | null
  overtime_s: number | null
  score_total: number | null
  score_available: number | null
  sensor_connected: boolean | null
  distance_cm: number | null
}

type SessionDetail = SessionRow & {
  score?: { total: number | null; available: number | null; categories: Category[] } | null
  counts?: Record<string, Record<string, number>> | null
  events?: { time: string; type: string; level: string; peak_cms2?: number; duration_s?: number; direction?: string | null; turn_deg?: number | null }[] | null
  clock?: string | null
  result_json?: unknown
}

type PlayerDetail = {
  id: number
  name: string
  phone: string
  extra_attempts: number
  attempts_allowed: number
  attempts_used: number
  attempts_left: number
  consent_at: string | null
  created_at: string
  deleted_at: string | null
  rank: number | null
  best_score: number | null
  sessions: SessionDetail[]
}

type Page<T> = { items: T[]; total: number; page: number; page_size: number }

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

function SessionScore({ s }: { s: SessionDetail }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-xl bg-ink-800 p-3">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-semibold">Attempt {s.attempt_no}</span>
        <StatusBadge status={s.status} />
        <span className="text-2xl font-black tabular">{fmtScore(s.score_total)}</span>
        <span className="text-slate-400">{s.clock ?? fmtTime(s.elapsed_s)}</span>
        {s.end_reason && <span className="text-xs text-slate-400">{s.end_reason}</span>}
        <span className="ml-auto text-xs text-slate-400">{fmtDateTime(s.created_at)}</span>
        {(s.events?.length || s.score) && (
          <button className="btn-ghost text-xs" onClick={() => setOpen(!open)}>
            {open ? 'Hide' : 'Details'}
          </button>
        )}
      </div>
      {open && (
        <div className="mt-3 space-y-3 text-sm">
          {s.score?.categories?.length ? (
            <div className="overflow-x-auto">
            <table className="w-full">
              <tbody>
                {s.score.categories.map((c) => (
                  <tr key={c.key}>
                    <td className="py-1">{c.name ?? c.key}</td>
                    <td className="py-1 tabular">
                      {fmtScore(c.kept ?? null)} / {fmtScore(c.available ?? null)}
                    </td>
                    <td className="py-1 text-slate-400">{c.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          ) : null}
          {s.events?.length ? (
            <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-slate-400">
                  <th className="text-left">Time</th>
                  <th className="text-left">Event</th>
                  <th className="text-left">Level</th>
                  <th className="text-right">Peak cm/s²</th>
                  <th className="text-right">Dur s</th>
                  <th className="text-right">Turn</th>
                </tr>
              </thead>
              <tbody>
                {s.events.map((e, i) => (
                  <tr key={i}>
                    <td>{e.time}</td>
                    <td>{e.type}</td>
                    <td>{e.level}</td>
                    <td className="text-right tabular">{e.peak_cms2 ?? ''}</td>
                    <td className="text-right tabular">{e.duration_s ?? ''}</td>
                    <td className="text-right tabular">{e.turn_deg ? `${e.direction ?? ''} ${e.turn_deg}°` : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          ) : (
            <div className="text-slate-400">No driving events recorded.</div>
          )}
          {s.distance_cm !== null && <div className="text-slate-400">Distance: {s.distance_cm} cm</div>}
        </div>
      )}
    </div>
  )
}

function PlayerDrawer({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { call, user } = useAuth()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const q = useQuery({ queryKey: ['player', id], queryFn: () => call<PlayerDetail>(`/api/admin/players/${id}`), enabled: id !== null })
  const [name, setName] = useState('')
  useEffect(() => {
    if (q.data) setName(q.data.name)
  }, [q.data])
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['player', id] })
    qc.invalidateQueries({ queryKey: ['players'] })
  }
  const rename = useMutation({ mutationFn: () => call(`/api/admin/players/${id}`, { method: 'PATCH', body: { name } }), onSuccess: refresh })
  const grant = useMutation({ mutationFn: () => call(`/api/admin/players/${id}/grant-attempt`, { method: 'POST' }), onSuccess: refresh })
  const del = useMutation({
    mutationFn: () => call(`/api/admin/players/${id}`, { method: 'DELETE' }),
    onSuccess: () => {
      refresh()
      onClose()
    },
  })
  const p = q.data
  return (
    <Drawer open={id !== null} onClose={onClose} title={p ? p.name : 'Player'}>
      <ErrorNote error={q.error ?? rename.error ?? grant.error ?? del.error} />
      {p && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 text-sm">
            <div>
              <div className="text-slate-400">Phone</div>
              <div className="tabular">{p.phone}</div>
            </div>
            <div>
              <div className="text-slate-400">Attempts</div>
              <div>
                {p.attempts_used} used of {p.attempts_allowed} ({p.extra_attempts} extra) · {p.attempts_left} left
              </div>
            </div>
            <div>
              <div className="text-slate-400">Best / rank</div>
              <div>
                {fmtScore(p.best_score)} {p.rank ? `· #${p.rank}` : ''}
              </div>
            </div>
            <div>
              <div className="text-slate-400">Consent</div>
              <div>{fmtDateTime(p.consent_at)}</div>
            </div>
          </div>
          {!p.deleted_at && (
            <>
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  rename.mutate()
                }}
              >
                <input className="input" value={name} maxLength={40} onChange={(e) => setName(e.target.value)} />
                <button className="btn-ghost" disabled={name === p.name || rename.isPending}>
                  Save name
                </button>
              </form>
              <div className="flex flex-wrap gap-3">
                <button
                  className="btn-primary"
                  disabled={grant.isPending}
                  onClick={async () => {
                    if (await confirm({ title: `Give ${p.name} one extra attempt?`, confirmLabel: 'Grant +1' })) grant.mutate()
                  }}
                >
                  Grant +1 attempt
                </button>
                {user?.role === 'admin' && (
                  <button
                    className="btn-danger"
                    disabled={del.isPending}
                    onClick={async () => {
                      const ok = await confirm({
                        title: `Delete ${p.name}'s personal data?`,
                        message: 'Name and phone number are removed permanently. Scores stay as anonymous statistics and leave the leaderboard. This cannot be undone.',
                        confirmLabel: 'Delete personal data',
                        danger: true,
                      })
                      if (ok) del.mutate()
                    }}
                  >
                    Delete player
                  </button>
                )}
              </div>
            </>
          )}
          <div className="space-y-2">
            <h3 className="font-semibold">Attempts</h3>
            {p.sessions.length === 0 && <div className="text-slate-400">No attempts yet.</div>}
            {p.sessions.map((s) => (
              <SessionScore key={s.id} s={s} />
            ))}
          </div>
        </div>
      )}
    </Drawer>
  )
}

export function PlayersPage() {
  const { call } = useAuth()
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [sel, setSel] = useState<number | null>(null)
  const dq = useDebounced(q)
  const list = useQuery({
    queryKey: ['players', dq, page],
    queryFn: () => call<Page<PlayerRow>>(`/api/admin/players?q=${encodeURIComponent(dq)}&page=${page}&page_size=50`),
    placeholderData: keepPreviousData,
    refetchInterval: 10000,
  })
  return (
    <div>
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
        <h1 className="text-2xl font-bold">Players</h1>
        <input
          className="input w-full sm:max-w-sm"
          placeholder="Search name or phone"
          value={q}
          onChange={(e) => {
            setQ(e.target.value)
            setPage(1)
          }}
        />
      </div>
      <ErrorNote error={list.error} />
      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead>
            <tr>
              <th className="th">Name</th>
              <th className="th">Phone</th>
              <th className="th">Attempts</th>
              <th className="th text-right">Best</th>
              <th className="th">Last played</th>
            </tr>
          </thead>
          <tbody>
            {(list.data?.items ?? []).map((p) => (
              <tr key={p.id} className="cursor-pointer border-t border-ink-700 hover:bg-ink-700" onClick={() => setSel(p.id)}>
                <td className="td font-semibold">{p.name}</td>
                <td className="td tabular">{p.phone}</td>
                <td className="td tabular">
                  {p.attempts_used} / {p.attempts_allowed}
                </td>
                <td className="td text-right font-bold tabular">{fmtScore(p.best_score)}</td>
                <td className="td">{fmtDateTime(p.last_played)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={page} pageSize={50} total={list.data?.total ?? 0} onPage={setPage} />
      <PlayerDrawer id={sel} onClose={() => setSel(null)} />
    </div>
  )
}

function SessionDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { call } = useAuth()
  const q = useQuery({ queryKey: ['session-admin', id], queryFn: () => call<SessionDetail>(`/api/admin/sessions/${id}`), enabled: id !== null })
  return (
    <Drawer open={id !== null} onClose={onClose} title="Session">
      <ErrorNote error={q.error} />
      {q.data && (
        <div className="space-y-3 text-sm">
          <div className="flex items-center gap-3">
            <span className="text-lg font-semibold">{q.data.player_name}</span>
            <StatusBadge status={q.data.status} />
            <span className="text-slate-400">attempt {q.data.attempt_no}</span>
          </div>
          <div className="font-mono text-xs text-slate-400">{q.data.id}</div>
          <div className="text-3xl font-black">{fmtScore(q.data.score_total)}</div>
          <div className="text-slate-400">End reason: {q.data.end_reason ?? '—'}</div>
          <h3 className="pt-2 font-semibold">Result as sent by the device</h3>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-ink-800 p-3 text-xs">{JSON.stringify(q.data.result_json, null, 2) ?? 'none'}</pre>
        </div>
      )}
    </Drawer>
  )
}

export function SessionsPage() {
  const { call } = useAuth()
  const [status, setStatus] = useState('')
  const [q, setQ] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [page, setPage] = useState(1)
  const [sel, setSel] = useState<string | null>(null)
  const dq = useDebounced(q)
  const params = new URLSearchParams({ page: String(page), page_size: '50' })
  if (status) params.set('status', status)
  if (dq) params.set('q', dq)
  if (from) params.set('date_from', from)
  if (to) params.set('date_to', to)
  const list = useQuery({
    queryKey: ['sessions', params.toString()],
    queryFn: () => call<Page<SessionRow>>(`/api/admin/sessions?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 5000,
  })
  return (
    <div>
      <h1 className="mb-4 text-2xl font-bold">Sessions</h1>
      <div className="mb-4 grid gap-3 md:grid-cols-4">
        <select className="input" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1) }}>
          <option value="">All statuses</option>
          {['PENDING', 'COUNTDOWN', 'RUNNING', 'FINISHED', 'FAILED'].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <input className="input" placeholder="Name or phone" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} />
        <input className="input" type="date" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1) }} />
        <input className="input" type="date" value={to} onChange={(e) => { setTo(e.target.value); setPage(1) }} />
      </div>
      <ErrorNote error={list.error} />
      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead>
            <tr>
              <th className="th">Created</th>
              <th className="th">Player</th>
              <th className="th">Phone</th>
              <th className="th">#</th>
              <th className="th">Status</th>
              <th className="th text-right">Score</th>
              <th className="th text-right">Time</th>
              <th className="th">End</th>
            </tr>
          </thead>
          <tbody>
            {(list.data?.items ?? []).map((s) => (
              <tr key={s.id} className="cursor-pointer border-t border-ink-700 hover:bg-ink-700" onClick={() => setSel(s.id)}>
                <td className="td whitespace-nowrap">{fmtDateTime(s.created_at)}</td>
                <td className="td">{s.player_name}</td>
                <td className="td tabular">{s.phone}</td>
                <td className="td">{s.attempt_no}</td>
                <td className="td">
                  <StatusBadge status={s.status} />
                </td>
                <td className="td text-right font-bold tabular">{fmtScore(s.score_total)}</td>
                <td className="td text-right tabular">{fmtTime(s.elapsed_s)}</td>
                <td className="td text-xs text-slate-400">{s.end_reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={page} pageSize={50} total={list.data?.total ?? 0} onPage={setPage} />
      <SessionDrawer id={sel} onClose={() => setSel(null)} />
    </div>
  )
}
