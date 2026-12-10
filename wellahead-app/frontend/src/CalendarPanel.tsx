import { useEffect, useState, type FormEvent } from 'react'
import {
  api, formatDate, offsetDate,
  WINDOWS, type BusyCategory, type CalendarBusy, type Session, type Window,
} from './api'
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

type Slice = { id: string; name: string; minutes: number }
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
  for (const block of busy ?? []) {
    const start = localParts(block.start, timeZone)
    const end = localParts(block.end, timeZone)
    const category = block.category ?? UNCATEGORISED
    for (let date = start.date, guard = 0; guard < 8; guard += 1) {
      const opens = date === start.date ? start.minutes : 0
      const closes = date === end.date ? end.minutes : 24 * 60
      const overlap = Math.min(closes, DAY_END) - Math.max(opens, DAY_START)
      if (overlap > 0) {
        const day = totals.get(date) ?? new Map<string, number>()
        day.set(category, (day.get(category) ?? 0) + overlap)
        totals.set(date, day)
      }
      if (date === end.date) break
      date = offsetDate(date, 1)
    }
  }

  const named = new Map(CATEGORIES.map(category => [category.id as string, category.name]))
  return Array.from({ length: days }, (_, index) => {
    const date = offsetDate(from, index)
    const day = totals.get(date) ?? new Map<string, number>()
    const order = [...CATEGORIES.map(category => category.id as string), UNCATEGORISED]
    const slices = order
      .filter(id => day.get(id))
      .map(id => ({ id, name: named.get(id) ?? 'Booked', minutes: day.get(id) as number }))
    return {
      date,
      label: formatDate(date, { day: 'numeric' }),
      weekday: formatDate(date, { weekday: 'long' }),
      total: slices.reduce((sum, slice) => sum + slice.minutes, 0),
      slices,
    }
  })
}

export function CalendarPanel({ session, onLoaded }: {
  session: Session
  /** Lets the dashboard header name the range actually read — freeBusy only answers per window. */
  onLoaded?: (calendar: CalendarBusy) => void
}) {
  const [days, setDays] = useState<Window>(14)
  const [start, setStart] = useState(session.today)
  const [end, setEnd] = useState(offsetDate(session.today, 3))
  const [calendar, setCalendar] = useState<CalendarBusy>()
  const [lookup, setLookup] = useState<CalendarBusy>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [hover, setHover] = useState<{ column: number; slice: string } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const query = new URLSearchParams({
      start_date: session.today,
      end_date: offsetDate(session.today, days),
      timezone: session.timezone,
    })
    setPending(true)
    setHover(null)
    setLookup(undefined)
    void api<CalendarBusy>('/calendar/busy?' + query, { signal: controller.signal }).then(
      data => { setCalendar(data); setError(''); setPending(false); onLoaded?.(data) },
      problem => {
        if (!controller.signal.aborted) { setError(problem.message); setPending(false) }
      },
    )
    return () => controller.abort()
  }, [session.today, session.timezone, days])

  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPending(true)
    setLookup(undefined)
    setError('')
    try {
      const query = new URLSearchParams({
        start_date: start,
        end_date: offsetDate(end, 1),
        timezone: session.timezone,
      })
      setLookup(await api<CalendarBusy>('/calendar/busy?' + query))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Calendar could not be loaded.')
    } finally {
      setPending(false)
    }
  }

  const chart = calendar?.busy ? columns(calendar.busy, session.today, days, session.timezone) : []
  const present = CATEGORIES.filter(category =>
    chart.some(column => column.slices.some(slice => slice.id === category.id)))
  const uncategorised = chart.some(column => column.slices.some(slice => slice.id === UNCATEGORISED))
  const tip = hover ? chart[hover.column]?.slices.find(slice => slice.id === hover.slice) : undefined
  const result = lookup ?? calendar
  const format = new Intl.DateTimeFormat(undefined, {
    timeZone: session.timezone, dateStyle: 'medium', timeStyle: 'short',
  })

  return <section className="panel calendar-panel" aria-labelledby="calendar-title">
    <div className="section-heading">
      <div>
        <h2 id="calendar-title">Calendar availability</h2>
        <p className="muted small">
          Open time, next {days} days · Hours between 8 AM and 8 PM
          {present.length ? ', by what kind of commitment it is' : ''}.
        </p>
      </div>
      <div className="window-toggle" role="group" aria-label="Days ahead">
        {WINDOWS.map(choice => <button key={choice} type="button" className="window-option"
          aria-pressed={days === choice} onClick={() => setDays(choice)}>{choice}d</button>)}
      </div>
    </div>

    <form className="calendar-form" onSubmit={load}>
      <label>Start date <input type="date" value={start}
        onChange={event => setStart(event.target.value)} required /></label>
      <label>End date <input type="date" min={start || undefined} value={end}
        onChange={event => setEnd(event.target.value)} required /></label>
      <button disabled={pending} className="secondary">Read calendar</button>
    </form>

    {pending && !calendar && <p className="empty" role="status">Checking calendar…</p>}
    {error && <p role="alert">{error}</p>}
    {calendar && calendar.busy === null &&
      <p className="warning">Availability unknown ({calendar.error_code}).</p>}

    {calendar?.busy && <>
      <div className="chart-legend">
        {present.map(category => <span key={category.id}>
          <span className={`metric-dot cat-dot--${category.id}`} aria-hidden="true" />{category.name}
        </span>)}
        {uncategorised && <span><span className="metric-dot cat-dot--booked" aria-hidden="true" />Booked</span>}
        <span><span className="metric-dot cat-dot--open" aria-hidden="true" />Open</span>
      </div>

      <div className="stack-chart">
        <div className="stack-axis" aria-hidden="true"><span>12h</span><span>6h</span><span>0</span></div>
        <div className="stack-columns">
          {tip && hover && <div className="stack-tip" role="status"
            style={{ left: `${((hover.column + 0.5) / days) * 100}%` }}>
            <strong>{tip.name}</strong> · {formatMinutes(tip.minutes)}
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
            <span className="stack-label">{column.label}</span>
          </div>)}
        </div>
      </div>

      <p className="muted small">
        {present.length
          ? 'Hover a block for its time. WellAhead sees that time is booked, never what it is called.'
          : 'Your calendar returns busy times only, so blocks are not split by kind here.'}
      </p>
    </>}

    {result && <div className="calendar-result" aria-live="polite">
      {lookup && <p className="small muted">
        {formatDate(lookup.start_date)} – {formatDate(offsetDate(lookup.end_date, -1))}
      </p>}
      {result.busy === null
        ? <p className="warning">Availability unknown ({result.error_code}).</p>
        : result.busy.length === 0
          ? <p className="empty">No busy periods returned for these dates.</p>
          : <ul className="busy-list" aria-label="Busy periods"
              tabIndex={result.busy.length > 3 ? 0 : undefined}>
              {result.busy.map(period => <li key={period.start}>
                {format.formatRange(new Date(period.start), new Date(period.end))}
              </li>)}
            </ul>}
      {result.fetched_at && <p className="small muted">Checked {format.format(new Date(result.fetched_at))}</p>}
    </div>}
  </section>
}
