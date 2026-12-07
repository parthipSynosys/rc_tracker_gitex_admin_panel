export function fmtTime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—'
  const s = Math.max(0, seconds)
  const m = Math.floor(s / 60)
  const rest = s - m * 60
  return `${m}:${rest.toFixed(1).padStart(4, '0')}`
}

export function fmtScore(v: number | null | undefined): string {
  if (v === null || v === undefined) return '--'
  return Number.isInteger(v) ? String(v) : v.toFixed(1)
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function digitsOnly(s: string): string {
  return s.replace(/\D/g, '')
}

/** Friendly kiosk message per API error code. */
export const KIOSK_ERRORS: Record<string, string> = {
  INVALID_NAME: 'Please enter your name.',
  INVALID_PHONE: 'Please enter your phone number.',
  CONSENT_REQUIRED: 'Please tick the box to agree before driving.',
  NO_ATTEMPTS_LEFT: "You've used all your chances. Thanks for playing!",
  TRACK_BUSY: 'Someone is driving right now. Please wait a moment and try again.',
  KIOSK_CLOSED: 'Registration is closed right now.',
  DEVICE_OFFLINE: "The track isn't responding. Please ask a staff member.",
  DEVICE_REJECTED: "The track couldn't start your game. Please try again in a moment.",
  RATE_LIMITED: 'Too many tries. Please wait a minute.',
  NETWORK: 'No connection to the server. Please ask a staff member.',
  NOT_IN_OVERTIME: 'Your game has already ended.',
}

export function kioskError(code: string | undefined): string {
  return (code && KIOSK_ERRORS[code]) || 'Something went wrong. Please try again.'
}
