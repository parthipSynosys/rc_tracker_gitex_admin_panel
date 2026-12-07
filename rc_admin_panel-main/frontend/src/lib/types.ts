export type EventCounts = { BRAKE?: number; ACCEL?: number; CORNER?: number; [k: string]: number | undefined }

export type Current = {
  session_id: string | null
  driver: string | null
  attempt: number | null
  max_attempts: number | null
  status: string | null
  state: string | null
  clock: string | null
  elapsed_s: number | null
  countdown_left: number | null
  live_score: number | null
  events: EventCounts | null
  sensor_connected: boolean | null
  // admin only
  name?: string
  phone?: string
  player_id?: number
}

export type KioskState = {
  device_online: boolean
  busy: boolean
  kiosk_open: boolean
  event_name: string
  countdown_s: number
  max_attempts: number
  result_screen_s: number
  leaderboard_size: number
  default_phone_region: string
  current: Current | null
}

export type LeaderboardEntry = {
  rank: number
  display_name: string
  phone_masked: string
  best_score: number
  best_time_s: number | null
}

export type CheckResult = { attempts_left: number; max_attempts: number }

export type SessionStart = {
  session_id: string
  attempt: number
  max_attempts: number
  attempts_left_after: number
  countdown_s: number
}

export type Category = { key: string; name?: string; kept?: number; available?: number; lost?: number; detail?: string }

export type SessionView = {
  session_id: string
  status: 'PENDING' | 'COUNTDOWN' | 'RUNNING' | 'FINISHED' | 'FAILED'
  display_name: string
  attempt: number
  max_attempts: number
  attempts_left: number
  end_reason: string | null
  elapsed_s: number | null
  overtime_s: number | null
  clock: string | null
  sensor_connected: boolean | null
  score_total: number | null
  score_available: number | null
  categories: Category[]
  counts: Record<string, Record<string, number>> | null
  rank: number | null
  best_score: number | null
}

export type AttemptResult = {
  attempt: number
  score_total: number | null
  score_available: number | null
  elapsed_s: number | null
  end_reason: string | null
}

/** Every played attempt + best score. From /api/sessions/{id}/summary (with display_name) or /api/players/results. */
export type PlayerResults = {
  display_name?: string
  attempts: AttemptResult[]
  best_score: number | null
  best_attempt: number | null
  rank: number | null
  attempts_left: number
  max_attempts: number
  /** Entries in the raffle draw from the best score so far (0 = not in the draw yet). */
  raffle_entries?: number
}

export type LiveStatus = {
  type: 'status'
  device_id: string
  online: boolean
  busy: boolean
  session_id: string | null
  state: string
  countdown_left: number | null
  clock: string | null
  elapsed_s: number | null
  live_score: number | null
  events: EventCounts | null
  sensor_connected: boolean | null
  driver: string | null
  attempt: number | null
  max_attempts: number | null
  active_session_id: string | null
  camera_ok?: boolean
  name?: string
}

export type LiveMessage =
  | LiveStatus
  | { type: 'hello'; state: KioskState }
  | { type: 'device'; device_id: string; online: boolean }
  | {
      type: 'session'
      event: string
      session_id: string
      driver?: string
      reason?: string
      attempt?: number
      max_attempts?: number
      /** Set when the track's START button started this session for the player on that result screen. */
      previous_session_id?: string
    }
  | { type: 'result'; session_id: string; driver: string; score_total: number | null }
  | { type: 'leaderboard' }
  | { type: 'kiosk' }
