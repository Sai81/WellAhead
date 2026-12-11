import { useState, type CSSProperties } from 'react'
import { formatDate, offsetDate, type BusyCategory, type CalendarBusy } from './api'
import { formatMinutes } from './charts'

/** The hours the dashboard counts as plannable. Open time outside them isn't much use. */
const DAY_START = 8 * 60
const DAY_END = 20 * 60
const PLANNABLE = DAY_END - DAY_START

/**
 * Categories in stacking order. Six is the ceiling: past roughly seven, colours stop being
 * tellable apart, so the backend folds its eleven event kinds into these. The order is the one
 * that passed colour-blind separation checks on this background — reordering can break it.
 */
const CATEGORIES: { id: BusyCategory; name: string }[] = [
  { id: 'classes', name: 'Classes & labs' },
  { id: 'study', name: 'Study' },
  { id: 'exams', name: 'Exams' },
  { id: 'work', name: 'Work & interviews' },
  { id: 'exercise', name: 'Exercise' },
  { id: 'life', name: 'Life & travel' },
]
const UNCATEGORISED = 'booked'
/** Activities a started plan added. They get their own slice so they can't pass for the student's. */
const WELLAHEAD = 'wellahead'

type Added = { title: string; start: string; end: string }
type Slice = { id: string; name: string; minutes: number; added?: Added[] }
type Column = { date: string; label: string; weekday: string; total: number; slices: Slice[] }

/** An instant as the local calendar day and minutes past midnight in the session's timezone. */
function localParts(iso: string, timeZone: string) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hour12: false,
    }).formatToParts(new Date(iso)).map(part => [part.type, part.value]),
  )
  const hour = Number(parts.hour) % 24
  return { date: `${parts.year}-${parts.month}-${parts.day}`, minutes: hour * 60 + Number(parts.minute) }
}

/**
 * Booked minutes per day per category, counting only 8 AM to 8 PM and splitting a block that
 * runs past midnight across both days.
 */
function columns(busy: CalendarBusy['busy'], from: string, days: number, timeZone: string): Column[] {
  const totals = new Map<string, Map<string, number>>()
  const added = new Map<string, Added[]>()
  for (const block of busy ?? []) {
    const start = localParts(block.start, timeZone)
    const end = localParts(block.end, timeZone)
    const category = block.source === 'wellahead' ? WELLAHEAD : block.category ?? UNCATEGORISED
    for (let date = start.date, guard = 0; guard < 8; guard += 1) {
      const opens = date === start.date ? start.minutes : 0
      const closes = date === end.date ? end.minutes : 24 * 60
      const overlap = Math.min(closes, DAY_END) - Math.max(opens, DAY_START)
      if (overlap > 0) {
        const day = totals.get(date) ?? new Map<string, number>()
        day.set(category, (day.get(category) ?? 0) + overlap)
        totals.set(date, day)
        // Only WellAhead's own titles are kept: it never shows what the student's events are called.
        if (category === WELLAHEAD) {
          added.set(date, [...(added.get(date) ?? []),
            { title: block.title ?? 'Activity', start: block.start, end: block.end }])
        }
      }
      if (date === end.date) break
      date = offsetDate(date, 1)
    }
  }

  const named = new Map(CATEGORIES.map(category => [category.id as string, category.name]))
  named.set(WELLAHEAD, 'Scheduled by WellAhead')
  return Array.from({ length: days }, (_, index) => {
    const date = offsetDate(from, index)
    const day = totals.get(date) ?? new Map<string, number>()
    const order = [...CATEGORIES.map(category => category.id as string), UNCATEGORISED, WELLAHEAD]
    const slices = order
      .filter(id => day.get(id))
      .map(id => ({
        id, name: named.get(id) ?? 'Booked', minutes: day.get(id) as number,
        added: id === WELLAHEAD ? added.get(date) : undefined,
      }))
    return {
      date,
      label: formatDate(date, { day: 'numeric' }),
      weekday: formatDate(date, { weekday: 'long' }),
      total: slices.reduce((sum, slice) => sum + slice.minutes, 0),
      slices,
    }
  })
}

/** "5h30", "6h", "45m": short enough for a phone-width column. */
const compact = (minutes: number) => {
  const hours = Math.floor(minutes / 60)
  const rest = Math.round(minutes % 60)
  return hours ? `${hours}h${rest ? String(rest).padStart(2, '0') : ''}` : `${rest}m`
}

/**
 * Minutes booked after 8 PM, counting the small hours (to 4 AM) as part of the evening before,
 * since a study block that runs to 2 AM belongs to that night.
 */
function eveningMinutes(busy: CalendarBusy['busy'], from: string, days: number, timeZone: string) {
  const totals = new Map<string, number>()
  for (const block of busy ?? []) {
    const start = localParts(block.start, timeZone)
    const end = localParts(block.end, timeZone)
    for (let date = start.date, guard = 0; guard < 8; guard += 1) {
      const opens = date === start.date ? start.minutes : 0
      const closes = date === end.date ? end.minutes : 24 * 60
      const late = Math.min(closes, 24 * 60) - Math.max(opens, DAY_END)
      if (late > 0) totals.set(date, (totals.get(date) ?? 0) + late)
      const small = Math.min(closes, 4 * 60) - Math.max(opens, 0)
      if (small > 0) {
        const night = offsetDate(date, -1)
        totals.set(night, (totals.get(night) ?? 0) + small)
      }
      if (date === end.date) break
      date = offsetDate(date, 1)
    }
  }
  return Array.from({ length: days }, (_, index) => totals.get(offsetDate(from, index)) ?? 0)
}

/**
 * Booked hours per day between 8 AM and 8 PM, stacked by kind of commitment, with the open time
 * above. Shared by the dashboard (days ahead) and Back on track (days just past), so both read
 * the same way.
 */
export function BusyStack({ busy, from, days, timeZone, label = 'day', showEvening = false }: {
  busy: NonNullable<CalendarBusy['busy']>
  from: string
  days: number
  timeZone: string
  /** Column labels: the day of the month (dashboard) or the weekday (Back on track). */
  label?: 'day' | 'weekday'
  /** Add a row for time booked after 8 PM. Looking back, late nights are often the story. */
  showEvening?: boolean
}) {
  const [hover, setHover] = useState<{ column: number; slice: string } | null>(null)
  const chart = columns(busy, from, days, timeZone)
  const present = CATEGORIES.filter(category =>
    chart.some(column => column.slices.some(slice => slice.id === category.id)))
  const uncategorised = chart.some(column => column.slices.some(slice => slice.id === UNCATEGORISED))
  const scheduled = chart.some(column => column.slices.some(slice => slice.id === WELLAHEAD))
  const tip = hover ? chart[hover.column]?.slices.find(slice => slice.id === hover.slice) : undefined
  const clock = new Intl.DateTimeFormat(undefined, { timeZone, hour: 'numeric', minute: '2-digit' })
  const evening = showEvening ? eveningMinutes(busy, from, days, timeZone) : []

  return <>
    <ul className="chart-legend">
      {present.map(category => <li key={category.id}>
        <span className={`metric-dot cat-dot--${category.id}`} aria-hidden="true" />{category.name}
      </li>)}
      {uncategorised && <li><span className="metric-dot cat-dot--booked" aria-hidden="true" />Booked</li>}
      {scheduled && <li><span className="metric-dot cat-dot--wellahead" aria-hidden="true" />Scheduled by WellAhead</li>}
      <li><span className="metric-dot cat-dot--open" aria-hidden="true" />Open</li>
    </ul>

    <div className={evening.some(Boolean) ? 'stack-chart stack-chart--evening' : 'stack-chart'}>
      <div className="stack-axis" aria-hidden="true"><span>12h</span><span>6h</span><span>0</span></div>
      <div className="stack-columns">
        {tip && hover && <div className={tip.added ? 'stack-tip stack-tip--added' : 'stack-tip'} role="status"
          style={{ '--tip-x': `${((hover.column + 0.5) / days) * 100}%` } as CSSProperties}>
          <strong>{tip.name}</strong> · {formatMinutes(tip.minutes)}
          {tip.added?.map(event => <span key={event.start} className="stack-tip-event">
            {/* Non-breaking spaces: a long title may wrap, the time range stays in one piece. */}
            {event.title} · {clock.formatRange(new Date(event.start), new Date(event.end)).replace(/\s/g, '\u00a0')}
          </span>)}
          <span>{chart[hover.column].weekday} · {formatMinutes(chart[hover.column].total)} booked</span>
        </div>}
        {chart.map((column, index) => <div key={column.date} className="stack-column">
          <div className="stack-bar" role="img" aria-label={
            column.total === 0
              ? `${column.weekday} ${column.label}: nothing booked`
              : `${column.weekday} ${column.label}: ${formatMinutes(column.total)} booked (${
                  column.slices.map(slice => `${slice.name} ${formatMinutes(slice.minutes)}`).join(', ')
                }), ${formatMinutes(Math.max(0, PLANNABLE - column.total))} open`
          }>
            <div className="stack-open" style={{ height: `${(Math.max(0, PLANNABLE - column.total) / PLANNABLE) * 100}%` }} />
            {column.slices.map(slice => <div key={slice.id}
              className={`stack-slice cat-fill--${slice.id}${hover && !(hover.column === index && hover.slice === slice.id) ? ' is-dim' : ''}`}
              style={{ height: `${(slice.minutes / PLANNABLE) * 100}%` }}
              onMouseEnter={() => setHover({ column: index, slice: slice.id })}
              onMouseLeave={() => setHover(null)} />)}
          </div>
          <span className="stack-label">{label === 'weekday' ? formatDate(column.date, { weekday: 'short' }) : column.label}</span>
          {evening.some(Boolean) && <span className={evening[index] >= 120 ? 'stack-evening is-late' : 'stack-evening'}
            aria-label={`${column.weekday}: ${evening[index] ? formatMinutes(evening[index]) : 'nothing'} booked after 8 PM`}>
            {evening[index] ? compact(evening[index]) : '–'}
          </span>}
        </div>)}
      </div>
    </div>

    {evening.some(Boolean) && <p className="muted small stack-evening-note">
      Bottom row: time booked after 8 PM, counting the small hours as the night before.
    </p>}
    <p className="muted small">
      {present.length
        ? `Hover a block for its time. WellAhead sees that time is booked, never what ${scheduled ? 'your other events are' : 'it is'} called.`
        : 'Your calendar returns busy times only, so blocks are not split by kind here.'}
      {scheduled && ' Striped blocks are activities WellAhead added; hover one for its name.'}
    </p>
  </>
}
