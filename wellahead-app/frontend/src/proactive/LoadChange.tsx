import { useEffect, useState } from 'react'
import { api, offsetDate, type BusyCategory, type BusyInterval, type CalendarBusy } from '../api'
import type { GroupedCalendar } from '../reactive/types'

/** The strip's categories, in its order, plus the catch-all for calendars that don't label events. */
const CATEGORIES: { id: BusyCategory | 'booked'; name: string }[] = [
  { id: 'classes', name: 'Classes & labs' },
  { id: 'study', name: 'Study' },
  { id: 'exams', name: 'Exams' },
  { id: 'work', name: 'Work & interviews' },
  { id: 'exercise', name: 'Exercise' },
  { id: 'life', name: 'Life & travel' },
  { id: 'booked', name: 'Other booked time' },
]

const minutes = (block: { start: string; end: string }) =>
  (new Date(block.end).getTime() - new Date(block.start).getTime()) / 60000

/** Booked minutes per category. WellAhead's own additions are left out — see the caption. */
function byCategory(blocks: BusyInterval[]): Map<string, number> {
  const totals = new Map<string, number>()
  for (const block of blocks) {
    if (block.source === 'wellahead') continue
    const id = block.category ?? 'booked'
    totals.set(id, (totals.get(id) ?? 0) + minutes(block))
  }
  return totals
}

/** "+2h", "−1h 30m", "+45m" — a chart label, so whole hours lose the trailing "00m". */
function signed(total: number): string {
  const sign = total > 0 ? '+' : '−'
  const value = Math.round(Math.abs(total))
  const hours = Math.floor(value / 60)
  const rest = value % 60
  if (!hours) return `${sign}${rest}m`
  return rest ? `${sign}${hours}h ${String(rest).padStart(2, '0')}m` : `${sign}${hours}h`
}

function list(names: string[]): string {
  if (names.length <= 1) return names[0] ?? ''
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

/**
 * How the days ahead differ from the same number of days just gone, by kind of commitment.
 *
 * The past window is read only for this chart. Nothing else in the look-ahead flow sees it: the
 * anticipations, the questions and the plan are all still built from the days ahead alone.
 */
export function LoadChange({ window, calendar, timezone }: {
  window: { start_date: string; end_date: string }
  calendar: GroupedCalendar
  timezone: string
}) {
  const [past, setPast] = useState<CalendarBusy>()
  const [failed, setFailed] = useState('')

  const days = Math.round(
    (Date.parse(window.end_date) - Date.parse(window.start_date)) / 86_400_000)
  const from = offsetDate(window.start_date, -days)

  useEffect(() => {
    const controller = new AbortController()
    const query = new URLSearchParams({ start_date: from, end_date: window.start_date, timezone })
    void api<CalendarBusy>('/calendar/busy?' + query, { signal: controller.signal }).then(
      data => { setPast(data); setFailed('') },
      problem => {
        if (!controller.signal.aborted) setFailed(problem instanceof Error ? problem.message : 'failed')
      },
    )
    return () => controller.abort()
  }, [from, window.start_date, timezone])

  if (failed) return <p className="warning small">The days behind you couldn’t be read ({failed}).</p>
  if (!past) return <p className="muted small" role="status">Reading the days behind you…</p>
  if (!past.busy) return <p className="warning small">
    The days behind you couldn’t be read ({past.error_code}), so there is nothing to compare against.
  </p>

  const before = byCategory(past.busy)
  const after = byCategory((calendar.days ?? []).flatMap(day => day.busy))
  const rows = CATEGORIES
    .map(category => ({ ...category, change: (after.get(category.id) ?? 0) - (before.get(category.id) ?? 0) }))
    .filter(row => Math.round(row.change) !== 0)
    .sort((a, b) => b.change - a.change)

  if (rows.length === 0) return <p className="muted small">
    The next {days} days are booked much like the {days} just gone — no kind of commitment moved by
    as much as a minute.
  </p>

  // One scale for both sides, so a bar's length means the same however it points.
  const widest = Math.max(...rows.map(row => Math.abs(row.change)))
  const up = rows.filter(row => row.change > 0)
  const down = rows.filter(row => row.change < 0)

  return <div className="px-change">
    <p className="small px-change-lede">
      Against the {days} days just gone, the next {days} give{' '}
      {up.length > 0 && <>more time to <strong>{list(up.map(r => r.name.toLowerCase()))}</strong></>}
      {up.length > 0 && down.length > 0 ? ', and ' : ''}
      {down.length > 0 && <>less to <strong>{list(down.map(r => r.name.toLowerCase()))}</strong></>}
      .
    </p>

    <div className="px-change-chart" role="img" aria-label={
      `Change in booked time over the next ${days} days against the ${days} before. ` +
      rows.map(row => `${row.name} ${signed(row.change)}`).join('. ') + '.'}>
      <div className="px-change-head" aria-hidden="true">
        <span />
        <span className="px-change-side px-change-neg">less time</span>
        <span className="px-change-side px-change-pos">more time</span>
      </div>
      {rows.map(row => <div key={row.id} className="px-change-row">
        <span className="px-change-name" title={row.name}>
          <span className={`metric-dot cat-dot--${row.id}`} aria-hidden="true" />{row.name}
        </span>
        {/* The reading follows the end of its own bar. The CSS leaves a gutter the width of a
            reading on each side, so a full-length bar stops short of the edge and its label
            lands in that gutter rather than being clipped. */}
        <span className="px-change-neg">
          <span className="px-change-track">
            {row.change < 0 && <>
              <span className="px-change-val">{signed(row.change)}</span>
              <span className={`px-change-bar cat-fill--${row.id}`}
                style={{ width: `${(Math.abs(row.change) / widest) * 100}%` }} />
            </>}
          </span>
        </span>
        <span className="px-change-pos">
          <span className="px-change-track">
            {row.change > 0 && <>
              <span className={`px-change-bar cat-fill--${row.id}`}
                style={{ width: `${(row.change / widest) * 100}%` }} />
              <span className="px-change-val">{signed(row.change)}</span>
            </>}
          </span>
        </span>
      </div>)}
    </div>

    <p className="muted small">
      All booked time, not only the 8 AM–8 PM window above. Activities WellAhead proposed are left
      out of both sides, so this is how your own week is changing.
    </p>
  </div>
}
