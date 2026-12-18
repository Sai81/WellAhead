import type { Metric, Unit } from './api'

/**
 * One place naming every routine, in the order the screens show them. Steps and sleep lead
 * because they are what a student recognises; the rest follow in the order the backend's
 * contracts.py lists them, so a reader comparing the two files sees the same sequence.
 */
export const METRIC_ORDER: Metric[] = [
  'steps', 'sleep', 'bedtime', 'wake_time',
  'active_zone_minutes', 'resting_hr', 'workout_minutes', 'calories_out',
]

export const LABELS: Record<Metric, string> = {
  steps: 'Daily steps',
  sleep: 'Main sleep',
  bedtime: 'Fell asleep at',
  wake_time: 'Woke up',
  active_zone_minutes: 'Active Zone Minutes',
  resting_hr: 'Resting heart rate',
  workout_minutes: 'Workout',
  calories_out: 'Calories burnt',
}

/** What one of these counts, for the "22 of 28 ___ recorded" line. */
export const PERIOD: Record<Metric, string> = {
  steps: 'days',
  sleep: 'nights',
  bedtime: 'nights',
  wake_time: 'mornings',
  active_zone_minutes: 'days',
  resting_hr: 'days',
  workout_minutes: 'days',
  calories_out: 'days',
}

export function formatMinutes(minutes: number): string {
  const rounded = Math.round(Math.abs(minutes))
  const hours = Math.floor(rounded / 60)
  const rest = rounded % 60
  return hours ? `${hours}h ${String(rest).padStart(2, '0')}m` : `${rest} min`
}

/**
 * Minutes after midnight as a wall clock. Bedtimes run past midnight and keep counting up, so
 * 1510 is 1:10 AM the next morning — the modulo is what wraps it back onto the clock face.
 */
export function formatClock(minutes: number): string {
  const total = ((Math.round(minutes) % 1440) + 1440) % 1440
  const hour = Math.floor(total / 60)
  const minute = total % 60
  const suffix = hour < 12 ? 'AM' : 'PM'
  return `${hour % 12 || 12}:${String(minute).padStart(2, '0')} ${suffix}`
}

/** A reading in the words its own routine is read in. */
export function formatReading(value: number, unit: Unit): string {
  if (unit === 'clock_minutes') return formatClock(value)
  if (unit === 'minutes') return formatMinutes(value)
  if (unit === 'bpm') return `${Math.round(value)} bpm`
  return Math.round(value).toLocaleString()
}

/** The unit word that follows a bare number, or '' where formatReading already carries it. */
export const SUFFIX: Record<Unit, string> = {
  steps: ' steps',
  minutes: '',
  clock_minutes: '',
  bpm: '',
  kcal: ' kcal',
}

/** The key each routine carries on a day of health data. Mirrors FIELDS in contracts.py. */
export const FIELD: Record<Metric, string> = Object.fromEntries(
  METRIC_ORDER.map(metric => [metric, metric === 'sleep' ? 'sleep_minutes' : metric]),
) as Record<Metric, string>

/** What to put a number in, in words. "clock_minutes" is a wall clock, not a count of minutes. */
export const UNIT_NOUN: Record<Unit, string> = {
  steps: 'steps',
  minutes: 'minutes',
  clock_minutes: 'minutes past midnight',
  bpm: 'beats per minute',
  kcal: 'kcal',
}

/** Axis ticks are shorter than a full reading: an hour mark, a thousands mark, or the number. */
export function formatTick(value: number, unit: Unit): string {
  if (unit === 'minutes') {
    if (value < 60 || value % 60 !== 0) return `${Math.round(value)}m`
    return `${value / 60}h`
  }
  if (unit === 'clock_minutes') return `${Math.round(value / 60)}h`
  if (unit === 'steps' || unit === 'kcal') {
    return value >= 1000 ? `${Math.round(value / 100) / 10}k` : String(Math.round(value))
  }
  return String(Math.round(value))
}
