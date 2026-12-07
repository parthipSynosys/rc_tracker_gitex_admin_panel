import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from 'react'

export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/50" onClick={onClose}>
      <aside
        className="h-full w-full max-w-3xl overflow-y-auto bg-ink-900 p-4 shadow-2xl md:p-6"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-xl font-bold">{title}</h2>
          <button className="btn-ghost" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {children}
      </aside>
    </div>
  )
}

type ConfirmOpts = { title: string; message?: ReactNode; confirmLabel?: string; danger?: boolean }
const ConfirmCtx = createContext<(o: ConfirmOpts) => Promise<boolean>>(async () => false)

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [opts, setOpts] = useState<ConfirmOpts | null>(null)
  const resolver = useRef<(v: boolean) => void>(() => {})
  const confirm = useCallback((o: ConfirmOpts) => {
    setOpts(o)
    return new Promise<boolean>((res) => {
      resolver.current = res
    })
  }, [])
  const close = (v: boolean) => {
    resolver.current(v)
    setOpts(null)
  }
  return (
    <ConfirmCtx.Provider value={confirm}>
      {children}
      {opts && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="alertdialog" aria-modal="true">
          <div className="card w-full max-w-md">
            <h3 className="text-lg font-bold">{opts.title}</h3>
            {opts.message && <div className="mt-2 text-slate-300">{opts.message}</div>}
            <div className="mt-6 flex justify-end gap-3">
              <button className="btn-ghost" onClick={() => close(false)}>
                Cancel
              </button>
              <button className={opts.danger ? 'btn-danger' : 'btn-primary'} onClick={() => close(true)} autoFocus>
                {opts.confirmLabel ?? 'Confirm'}
              </button>
            </div>
          </div>
        </div>
      )}
    </ConfirmCtx.Provider>
  )
}

export const useConfirm = () => useContext(ConfirmCtx)

export function StatusBadge({ status }: { status: string }) {
  const color: Record<string, string> = {
    PENDING: 'bg-slate-600',
    COUNTDOWN: 'bg-amber-600',
    RUNNING: 'bg-blue-600',
    FINISHED: 'bg-green-700',
    FAILED: 'bg-red-800',
  }
  return <span className={`rounded px-2 py-0.5 text-xs font-semibold ${color[status] ?? 'bg-slate-600'}`}>{status}</span>
}

export function Dot({ ok, label }: { ok: boolean | null | undefined; label?: string }) {
  const c = ok === null || ok === undefined ? 'bg-slate-500' : ok ? 'bg-green-400' : 'bg-red-500'
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`h-3 w-3 rounded-full ${c}`} />
      {label}
    </span>
  )
}

export function Pager({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  return (
    <div className="mt-3 flex flex-wrap items-center justify-end gap-3 text-sm text-slate-400">
      <span>
        {total} total · page {page}/{pages}
      </span>
      <button className="btn-ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        ‹
      </button>
      <button className="btn-ghost" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        ›
      </button>
    </div>
  )
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return <div className="rounded-lg bg-red-500/15 p-3 text-sm text-red-300">{(error as Error).message}</div>
}
