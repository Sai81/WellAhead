import { formatDate, offsetDate } from '../api'
import { formatReading } from '../metrics'
import type { Comparison, PlanItem } from './types'

export function formatMinutes(minutes: number): string {
  const rounded = Math.round(Math.abs(minutes))
  const hours = Math.floor(rounded / 60)
  const rest = rounded % 60
  return hours ? `${hours}h ${String(rest).padStart(2, '0')}m` : `${rest} min`
}

export function formatValue(item: Comparison, value: number | null): string {
  if (value === null) return '—'
  return formatReading(value, item.unit)
}

export function formatChange(item: Comparison): string {
  // Clock times are reported as the shift itself: "45 min later" says what moved, where a
  // percentage of minutes-after-midnight would be both tiny and meaningless.
  if (item.unit === 'clock_minutes') {
    if (item.shift === null || item.shift === undefined) return ''
    const minutes = Math.abs(Math.round(item.shift))
    return minutes === 0 ? 'About the same'
      : `${formatMinutes(minutes)} ${item.direction === 'higher' ? 'later' : 'earlier'}`
  }
  if (item.change === null) return ''
  const percent = Math.round(Math.abs(item.change) * 100)
  return percent === 0 ? 'About the same' : `${percent}% ${item.direction}`
}

/** Hours since midnight from a local ISO time such as 2026-12-01T09:30:00-05:00. */
export function localHours(iso: string): number {
  return Number(iso.slice(11, 13)) + Number(iso.slice(14, 16)) / 60
}

export function dayLabel(date: string, today: string): string {
  if (date === today) return 'Today'
  if (date === offsetDate(today, 1)) return 'Tomorrow'
  return formatDate(date, { weekday: 'long' })
}

export function itemWhen(item: PlanItem, today: string, timezone: string): { day: string; time: string } {
  if (item.repeat === 'daily' && !item.start) return { day: 'Each day', time: 'Any time' }
  const day = dayLabel(item.date, today)
  if (!item.start || !item.end) return { day, time: 'Your choice' }
  const format = new Intl.DateTimeFormat(undefined, { timeZone: timezone, hour: 'numeric', minute: '2-digit' })
  return { day, time: format.formatRange(new Date(item.start), new Date(item.end)) }
}
