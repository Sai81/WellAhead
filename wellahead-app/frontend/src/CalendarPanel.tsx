import { useEffect, useState } from 'react'
import { api, offsetDate, WINDOWS, type CalendarBusy, type Session, type Window } from './api'
import { BusyStack } from './BusyStack'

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
  </section>
}
