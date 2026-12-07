import { useState } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { ApiError } from '../lib/api'
import { AuthProvider, useAuth } from './auth'
import { AuditPage, ExportPage, LeaderboardPage, LivePage } from './pages'
// Settings and Staff pages hidden for now. To bring one back, uncomment its import, its link and its route below.
// import { SettingsPage } from './pages'
// import { UsersPage } from './pages'
import { PlayersPage, SessionsPage } from './players'
import { RafflePage } from './raffle'
import { ConfirmProvider } from './ui'

function Login() {
  const { login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  return (
    <div className="flex min-h-screen items-center justify-center p-6">
      <form
        className="card w-full max-w-sm space-y-4"
        onSubmit={async (e) => {
          e.preventDefault()
          setBusy(true)
          setError(null)
          try {
            await login(email, password)
          } catch (err) {
            setError(err instanceof ApiError ? err.message : 'Login failed')
          } finally {
            setBusy(false)
          }
        }}
      >
        <h1 className="text-2xl font-bold">Staff login</h1>
        <input className="input" type="text" autoCapitalize="none" autoCorrect="off" placeholder="Username or email" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
        <input className="input" type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} />
        {error && <div className="text-sm text-red-400">{error}</div>}
        <button className="btn-primary w-full" disabled={busy || !email || !password}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </div>
  )
}

function Shell() {
  const { user, logout } = useAuth()
  const [menuOpen, setMenuOpen] = useState(false) // phone only: the menu is hidden behind a button
  if (!user) return <Login />
  const isAdmin = user.role === 'admin'
  const links: [string, string, boolean][] = [
    ['live', 'Live', true],
    ['players', 'Players', true],
    ['sessions', 'Sessions', true],
    ['leaderboard', 'Leaderboard', true],
    ['raffle', 'Raffle draw', true],
    // ['settings', 'Settings', true],
    ['export', 'Export', isAdmin],
    ['audit', 'Audit log', isAdmin],
    // ['users', 'Staff', isAdmin],
  ]
  return (
    <div className="flex min-h-full flex-col md:flex-row">
      {/* Phone: top bar with a menu button. Hidden from tablet width up. */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-ink-600 bg-gradient-to-b from-header-top to-header-bottom px-4 py-3 md:hidden">
        <div className="text-lg font-black text-brand">Driver Test Admin</div>
        <button className="btn-ghost" onClick={() => setMenuOpen((o) => !o)} aria-label="Menu" aria-expanded={menuOpen}>
          {menuOpen ? '✕' : '☰'}
        </button>
      </header>
      <nav
        className={`${menuOpen ? 'flex' : 'hidden'} flex-col gap-1 border-ink-600 bg-gradient-to-b from-header-top to-header-bottom p-4 md:sticky md:border-r md:top-0 md:flex md:h-screen md:w-52 md:flex-none`}
      >
        <div className="mb-4 hidden text-lg font-black text-brand md:block">Driver Test Admin</div>
        {links
          .filter(([, , show]) => show)
          .map(([to, label]) => (
            <NavLink
              key={to}
              to={`/admin/${to}`}
              onClick={() => setMenuOpen(false)}
              className={({ isActive }) => `rounded-lg px-3 py-2 ${isActive ? 'bg-ink-600 font-semibold' : 'hover:bg-ink-700'}`}
            >
              {label}
            </NavLink>
          ))}
        <div className="mt-4 space-y-2 border-t border-ink-600 pt-4 text-sm text-slate-400 md:mt-auto">
          <div className="truncate">{user.email}</div>
          <div className="uppercase">{user.role}</div>
          <button className="btn-ghost w-full" onClick={logout}>
            Log out
          </button>
        </div>
      </nav>
      <main className="min-w-0 flex-1 p-4 md:p-6">
        <Routes>
          <Route path="live" element={<LivePage />} />
          <Route path="players" element={<PlayersPage />} />
          <Route path="sessions" element={<SessionsPage />} />
          <Route path="leaderboard" element={<LeaderboardPage />} />
          <Route path="raffle" element={<RafflePage />} />
          {/* <Route path="settings" element={<SettingsPage />} /> */}
          {isAdmin && <Route path="export" element={<ExportPage />} />}
          {isAdmin && <Route path="audit" element={<AuditPage />} />}
          {/* {isAdmin && <Route path="users" element={<UsersPage />} />} */}
          <Route path="*" element={<Navigate to="/admin/live" replace />} />
        </Routes>
      </main>
    </div>
  )
}

export default function AdminApp() {
  return (
    <AuthProvider>
      <ConfirmProvider>
        <div className="min-h-full bg-ink-900">
          <Shell />
        </div>
      </ConfirmProvider>
    </AuthProvider>
  )
}
