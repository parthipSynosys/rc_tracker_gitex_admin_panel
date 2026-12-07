import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { api, ApiError } from '../lib/api'

export type AdminUser = { id: number; email: string; role: 'admin' | 'operator' }
type Auth = {
  token: string | null
  user: AdminUser | null
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  call: <T>(path: string, opts?: { method?: string; body?: unknown }) => Promise<T>
}

// Staff token only (no player data) in sessionStorage: cleared when the browser tab closes.
const KEY = 'dtw_admin'
const Ctx = createContext<Auth | null>(null)

function load(): { token: string; user: AdminUser } | null {
  try {
    const raw = sessionStorage.getItem(KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState(load)

  const logout = useCallback(() => {
    sessionStorage.removeItem(KEY)
    setAuth(null)
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    const r = await api<{ token: string; user: AdminUser }>('/api/admin/login', { method: 'POST', body: { email, password } })
    sessionStorage.setItem(KEY, JSON.stringify(r))
    setAuth(r)
  }, [])

  const call = useCallback(
    async <T,>(path: string, opts: { method?: string; body?: unknown } = {}) => {
      try {
        return await api<T>(path, { ...opts, token: auth?.token })
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) logout()
        throw e
      }
    },
    [auth?.token, logout],
  )

  const value = useMemo(
    () => ({ token: auth?.token ?? null, user: auth?.user ?? null, login, logout, call }),
    [auth, login, logout, call],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): Auth {
  const c = useContext(Ctx)
  if (!c) throw new Error('useAuth outside AuthProvider')
  return c
}
