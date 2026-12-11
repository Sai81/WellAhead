import { useEffect, useState } from 'react'
import { api, offsetDate, WINDOWS, type CalendarBusy, type Session, type Window } from './api'
import { BusyStack } from './BusyStack'

/** Rows shown before the list scrolls. The CSS caps the height at exactly this many. */
const VISIBLE_EVENTS = 4

export function CalendarPanel({ session, onLoaded }: {
  session: Session
  /** Lets the dashboard header name the range actually read — freeBusy only answers per window. */
  onLoaded?: (calendar: CalendarBusy) => void
}) {
  const [days, setDays] = useState<Window>(14)
  const [calendar, setCalendar] = useState<CalendarBusy>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const query = new URLSearchParams({
      start_date: session.today,
      end_date: offsetDate(session.today, days),
      timezone: session.timezone,
    })
    setPending(true)
    void api<CalendarBusy>('/calendar/busy?' + query, { signal: controller.signal }).then(
      data => { setCalendar(data); setError(''); setPending(false); onLoaded?.(data) },
      problem => {
        if (!controller.signal.aborted) { setError(problem.message); setPending(false) }
      },
    )
    return () => controller.abort()
  }, [session.today, session.timezone, days])

  const categorised = Boolean(calendar?.busy?.some(block => block.category))
  const scheduled = calendar?.busy?.filter(block => block.source === 'wellahead') ?? []
  const eventDate = new Intl.DateTimeFormat(undefined, {
    timeZone: session.timezone, weekday: 'short', month: 'short', day: 'numeric',
  })
  const eventTime = new Intl.DateTimeFormat(undefined, {
    timeZone: session.timezone, hour: 'numeric', minute: '2-digit',
  })

  return <section className="panel calendar-panel" aria-labelledby="calendar-title">
    <div className="section-heading">
      <div>
        <h2 id="calendar-title">Open time, next {days} days</h2>
        <p className="muted small">
          Hours between 8 AM and 8 PM{categorised ? ', by what kind of commitment it is' : ''}.
        </p>
      </div>
      <div className="window-toggle" role="group" aria-label="Days ahead">
        {WINDOWS.map(choice => <button key={choice} type="button" className="window-option"
          aria-pressed={days === choice} onClick={() => setDays(choice)}>{choice}d</button>)}
      </div>
    </div>

    {pending && !calendar && <p className="empty" role="status">Checking calendar…</p>}
    {error && <p role="alert">{error}</p>}
    {calendar && calendar.busy === null &&
      <p className="warning">Availability unknown ({calendar.error_code}).</p>}

    {calendar?.busy && <BusyStack busy={calendar.busy} from={session.today} days={days} timeZone={session.timezone} />}

    {scheduled.length > 0 && <section className="wa-events" aria-labelledby="scheduled-events">
      <div className="wa-events-head">
        {/* The same striped swatch the chart uses, so this reads as a caption for the striped
            blocks above rather than as a separate widget bolted underneath. */}
        <h3 id="scheduled-events" className="wa-events-title">
          <span className="metric-dot cat-dot--wellahead" aria-hidden="true" />
          Proposed by WellAhead
        </h3>
        {scheduled.length > VISIBLE_EVENTS &&
          <span className="wa-events-count">{scheduled.length} total · scroll</span>}
      </div>
      <ul className="wa-events-list" tabIndex={0}>
        {scheduled.map(event => {
          const start = new Date(event.start)
          return <li key={event.start}>
            <strong className="wa-event-title" title={event.title}>{event.title}</strong>
            <span className="wa-event-when">
              {eventDate.format(start)} · {eventTime.formatRange(start, new Date(event.end))}
            </span>
          </li>
        })}
      </ul>
    </section>}
  </section>
}
