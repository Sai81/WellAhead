import { useEffect, useState, type FormEvent } from 'react'
import { api, formatDate, offsetDate, type CalendarBusy, type Session } from './api'

export function CalendarPanel({ session }: { session: Session }) {
  const [start, setStart] = useState(session.today)
  const [end, setEnd] = useState(offsetDate(session.today, 3))
  const [calendar, setCalendar] = useState<CalendarBusy>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (session.mode !== 'demo') return
    const controller = new AbortController()
    const query = new URLSearchParams({
      start_date: session.today, end_date: offsetDate(session.today, 4), timezone: session.timezone,
    })
    setPending(true)
    void api<CalendarBusy>('/calendar/busy?' + query, { signal: controller.signal }).then(
      data => { setCalendar(data); setPending(false) },
      problem => {
        if (!controller.signal.aborted) { setError(problem.message); setPending(false) }
      },
    )
    return () => controller.abort()
  }, [session.mode, session.today, session.timezone])

  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPending(true)
    setCalendar(undefined)
    setError('')
    try {
      const query = new URLSearchParams({ start_date: start, end_date: offsetDate(end, 1), timezone: session.timezone })
      setCalendar(await api<CalendarBusy>('/calendar/busy?' + query))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Calendar could not be loaded.')
    } finally { setPending(false) }
  }

  const format = new Intl.DateTimeFormat(undefined, {
    timeZone: session.timezone, dateStyle: 'medium', timeStyle: 'short',
  })

  return <section className="panel calendar-panel" aria-labelledby="calendar-title">
    <div className="section-heading">
      <div>
        <h2 id="calendar-title">Calendar availability</h2>
        <p className="muted small">Primary calendar · {session.timezone.replaceAll('_', ' ')}</p>
      </div>
    </div>
    <form className="calendar-form" onSubmit={load}>
      <label>Start date <input type="date" value={start} onChange={event => setStart(event.target.value)} required /></label>
      <label>End date <input type="date" min={start || undefined} value={end} onChange={event => setEnd(event.target.value)} required /></label>
      <button disabled={pending} className="secondary">Read calendar</button>
    </form>
    {pending && <p className="empty" role="status">Checking calendar…</p>}
    {error && <p role="alert">{error}</p>}
    {!pending && !calendar && !error && <p className="empty">Choose a date range to see when your calendar is busy.</p>}
    {calendar && <div className="calendar-result" aria-live="polite">
      <p className="small muted">{formatDate(calendar.start_date)} – {formatDate(offsetDate(calendar.end_date, -1))}</p>
      {calendar.busy === null
        ? <p className="warning">Availability unknown ({calendar.error_code}).</p>
        : calendar.busy.length === 0
          ? <p className="empty">No busy periods returned for these dates.</p>
          : <ul className="busy-list" aria-label="Busy periods"
              tabIndex={calendar.busy.length > 3 ? 0 : undefined}>
              {calendar.busy.map(period => <li key={period.start}>
                {format.formatRange(new Date(period.start), new Date(period.end))}
              </li>)}
            </ul>}
      {calendar.fetched_at && <p className="small muted">Checked {format.format(new Date(calendar.fetched_at))}</p>}
    </div>}
  </section>
}
