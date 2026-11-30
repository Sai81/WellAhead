export type Mode = 'demo' | 'live'
export type Metric = 'steps' | 'sleep'

export type Session = {
  mode: Mode
  connected: boolean
  csrf_token: string
  today: string
  timezone: string
}

export type HealthDays = {
  mode: Mode
  start_date: string
  end_date: string
  days: { date: string; steps: number | null; sleep_minutes: number | null }[]
  streams: Record<Metric, {
    status: 'ready' | 'not_fetched' | 'unavailable'
    usable_days: number
    last_success_at: string | null
    error_code: string | null
  }>
}

export type CalendarBusy = {
  mode: Mode
  start_date: string
  end_date: string
  timezone: string
  status: 'ready' | 'unavailable'
  error_code: string | null
  busy: { start: string; end: string }[] | null
  fetched_at: string | null
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api/v1' + path, init)
  const body = await response.json()
  if (!response.ok) throw new Error(body.error?.message ?? 'Could not load this information.')
  return body as T
}

export function offsetDate(day: string, amount: number): string {
  const date = new Date(day + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + amount)
  return date.toISOString().slice(0, 10)
}
