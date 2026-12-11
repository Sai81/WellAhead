export type Mode = 'demo' | 'live'
export type Metric =
  | 'steps' | 'sleep' | 'bedtime' | 'wake_time'
  | 'active_zone_minutes' | 'resting_hr' | 'workout_minutes' | 'calories_out'
export type Unit = 'steps' | 'minutes' | 'clock_minutes' | 'bpm' | 'kcal'

export type RoutineMetric = {
  metric: Metric
  unit: Unit
  usual: number | null
  goal: number | null
  usable_days: number
  required_days: number
  source_status: HealthDays['streams'][Metric]['status']
  last_success_at: string | null
}

export type ReferenceSettings = {
  mode: Mode
  start_date: string
  end_date: string
  reference_days: number
  metrics: RoutineMetric[]
}

/** The windows the dashboard offers for "usual" and for the days ahead. */
export const WINDOWS = [7, 14] as const
export type Window = (typeof WINDOWS)[number]

export type Session = {
  mode: Mode
  connected: boolean
  csrf_token: string
  today: string
  timezone: string
  google_configured: boolean
  can_refresh: boolean
  /** heart_rate is optional: everything else works without it. */
  capabilities: Record<'steps' | 'sleep' | 'heart_rate' | 'calendar', boolean>
  // 'model' means check-ins send data to the named language model; 'rules' means nothing leaves the app.
  assistant: { mode: 'model' | 'rules'; provider: string | null; model: string | null }
  /** Demo only: the disruption scenario this browser picked, or null for the default data. */
  demo_scenario?: string | null
}

export type HealthDays = {
  mode: Mode
  start_date: string
  end_date: string
  units: Record<Metric, Unit>
  days: { date: string; steps: number | null; sleep_minutes: number | null }[]
  streams: Record<Metric, {
    status: 'ready' | 'not_fetched' | 'unavailable' | 'partial'
    usable_days: number
    last_success_at: string | null
    error_code: string | null
  }>
}

/**
 * What kind of commitment a booked block is. Only demo data carries this: Google's freeBusy
 * endpoint returns times and nothing else, so live blocks arrive without a category and the
 * chart shows them as one "Booked" series.
 */
export type BusyCategory = 'classes' | 'study' | 'exams' | 'work' | 'exercise' | 'life'

export type BusyInterval = { start: string; end: string; category?: BusyCategory; title?: string; source?: 'wellahead' }

export type CalendarBusy = {
  mode: Mode
  start_date: string
  end_date: string
  timezone: string
  status: 'ready' | 'unavailable'
  error_code: string | null
  busy: BusyInterval[] | null
  fetched_at: string | null
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api/v1' + path, init)
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('WellAhead could not reach its server.')
  }
  const body = await response.json()
  if (!response.ok) throw new Error(body.error?.message ?? 'Could not load this information.')
  return body as T
}

export function write<T>(path: string, method: 'POST' | 'PUT' | 'DELETE', session: Session, body?: unknown) {
  return api<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}
export function offsetDate(day: string, amount: number): string {
  const date = new Date(day + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + amount)
  return date.toISOString().slice(0, 10)
}

export function formatDate(day: string, options: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' }): string {
  return new Intl.DateTimeFormat(undefined, { ...options, timeZone: 'UTC' }).format(new Date(day + 'T00:00:00Z'))
}
