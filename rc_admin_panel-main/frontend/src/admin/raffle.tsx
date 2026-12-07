import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { fmtDateTime, fmtScore } from '../lib/format'
import { useAuth } from './auth'
import { ErrorNote, useConfirm } from './ui'

type Ticket = {
  player_id: number
  name: string
  phone: string
  best_score: number | null
  games: number
  entries: number
  chance_pct: number
}
type Winner = { player_id: number | null; name: string; phone: string; entries: number | null; drawn_at: string; drawn_by: string }
type RaffleState = {
  rules: { label: string; entries: number }[]
  players: number
  total_entries: number
  tickets: Ticket[]
  winners: Winner[]
}
type DrawResult = { winner: Ticket; pool_players: number; pool_entries: number }

const SPIN_MS = 2500

export function RafflePage() {
  const { call } = useAuth()
  const qc = useQueryClient()
  const confirm = useConfirm()
  const q = useQuery({ queryKey: ['raffle'], queryFn: () => call<RaffleState>('/api/admin/raffle'), refetchInterval: 10000 })
  const [excludePrev, setExcludePrev] = useState(true)
  const [spinName, setSpinName] = useState<string | null>(null)
  const [result, setResult] = useState<DrawResult | null>(null)
  const spinTimer = useRef<ReturnType<typeof setInterval>>()

  const draw = useMutation({
    mutationFn: () => call<DrawResult>('/api/admin/raffle/draw', { method: 'POST', body: { exclude_previous_winners: excludePrev } }),
  })

  useEffect(() => () => clearInterval(spinTimer.current), [])

  async function onDraw() {
    const data = q.data
    if (!data) return
    const ok = await confirm({
      title: 'Draw a winner now?',
      message: excludePrev ? 'Previous winners are excluded. The draw is recorded in the audit log.' : 'Previous winners can win again. The draw is recorded in the audit log.',
      confirmLabel: 'Draw winner',
    })
    if (!ok) return
    setResult(null)
    // Show names flicking by while the server picks the winner (the server decides, not this animation).
    const names = data.tickets.flatMap((t) => Array(t.entries).fill(t.name) as string[])
    spinTimer.current = setInterval(() => setSpinName(names[Math.floor(Math.random() * names.length)] ?? '…'), 80)
    const started = Date.now()
    try {
      const r = await draw.mutateAsync()
      await new Promise((res) => setTimeout(res, Math.max(0, SPIN_MS - (Date.now() - started))))
      setResult(r)
    } finally {
      clearInterval(spinTimer.current)
      setSpinName(null)
      qc.invalidateQueries({ queryKey: ['raffle'] })
    }
  }

  const d = q.data
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Raffle draw</h1>
      <ErrorNote error={q.error ?? draw.error} />

      <div className="grid gap-4 md:grid-cols-3">
        <div className="card md:col-span-1">
          <h2 className="mb-2 font-semibold">Rules (best score of each player)</h2>
          <ul className="space-y-1 text-sm">
            {(d?.rules ?? []).map((r) => (
              <li key={r.label} className="flex justify-between gap-4">
                <span className="text-slate-300">{r.label}</span>
                <span className="font-bold">
                  {r.entries} {r.entries === 1 ? 'entry' : 'entries'}
                </span>
              </li>
            ))}
          </ul>
          <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-400">
            <span>
              Players: <b className="text-white">{d?.players ?? 0}</b>
            </span>
            <span>
              Total entries: <b className="text-white">{d?.total_entries ?? 0}</b>
            </span>
          </div>
        </div>

        <div className="card flex flex-col items-center justify-center gap-4 text-center md:col-span-2">
          {spinName && <div className="break-words text-3xl font-black text-slate-300 md:text-5xl">{spinName}</div>}
          {!spinName && result && (
            <div>
              <div className="text-sm uppercase tracking-widest text-brand">Winner</div>
              <div className="break-words text-3xl font-black md:text-5xl">{result.winner.name}</div>
              <div className="mt-1 text-slate-400">
                {result.winner.phone} · best {fmtScore(result.winner.best_score)} · {result.winner.entries}{' '}
                {result.winner.entries === 1 ? 'entry' : 'entries'} of {result.pool_entries} ({result.winner.chance_pct}%)
              </div>
            </div>
          )}
          {!spinName && !result && <div className="text-slate-400">Press the button to draw a winner.</div>}
          <button className="btn-primary h-14 px-10 text-xl" disabled={!d || d.total_entries === 0 || !!spinName} onClick={onDraw}>
            {spinName ? 'Drawing…' : 'Draw winner'}
          </button>
          <label className="flex items-center gap-2 text-sm text-slate-400">
            <input type="checkbox" className="h-4 w-4 accent-brand" checked={excludePrev} onChange={(e) => setExcludePrev(e.target.checked)} />
            Exclude previous winners
          </label>
        </div>
      </div>

      {d && d.winners.length > 0 && (
        <div className="card overflow-x-auto">
          <h2 className="mb-2 font-semibold">Winners drawn</h2>
          <table className="w-full">
            <thead>
              <tr>
                <th className="th">#</th>
                <th className="th">Name</th>
                <th className="th">Phone</th>
                <th className="th">Entries</th>
                <th className="th">Drawn</th>
                <th className="th">By</th>
              </tr>
            </thead>
            <tbody>
              {d.winners.map((w, i) => (
                <tr key={w.drawn_at + i} className="border-t border-ink-700">
                  <td className="td">{d.winners.length - i}</td>
                  <td className="td font-semibold">{w.name}</td>
                  <td className="td tabular">{w.phone}</td>
                  <td className="td">{w.entries ?? '—'}</td>
                  <td className="td">{fmtDateTime(w.drawn_at)}</td>
                  <td className="td text-slate-400">{w.drawn_by}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead>
            <tr>
              <th className="th">Name</th>
              <th className="th">Phone</th>
              <th className="th text-right">Games</th>
              <th className="th text-right">Best score</th>
              <th className="th text-right">Entries</th>
              <th className="th text-right">Chance</th>
            </tr>
          </thead>
          <tbody>
            {(d?.tickets ?? []).map((t) => (
              <tr key={t.player_id} className="border-t border-ink-700">
                <td className="td font-semibold">{t.name}</td>
                <td className="td tabular">{t.phone}</td>
                <td className="td text-right">{t.games}</td>
                <td className="td text-right font-bold tabular">{fmtScore(t.best_score)}</td>
                <td className="td text-right text-lg font-black text-brand">{t.entries}</td>
                <td className="td text-right text-slate-400">{t.chance_pct}%</td>
              </tr>
            ))}
            {d && d.tickets.length === 0 && (
              <tr>
                <td className="td text-slate-400" colSpan={6}>
                  No players have played yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
