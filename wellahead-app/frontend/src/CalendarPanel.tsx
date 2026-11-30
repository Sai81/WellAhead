import { useEffect, useState, type FormEvent } from 'react'
import { api, offsetDate, type CalendarBusy, type Session } from './api'

export function CalendarPanel({ session }: { session: Session }) {
  const [start, setStart] = useState(session.today)
  const [end, setEnd] = useState(offsetDate(session.today, 4))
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
      const query = new URLSearchParams({ start_date: start, end_date: end, timezone: session.timezone })
      setCalendar(await api<CalendarBusy>('/calendar/busy?' + query))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Calendar could not be loaded.')
    } finally { setPending(false) }
  }

  const format = new Intl.DateTimeFormat(undefined, {
    timeZone: session.timezone, dateStyle: 'medium', timeStyle: 'short',
  })

  return <section aria-labelledby="calendar-title">
    <h2 id="calendar-title">Calendar availability</h2>
    <p>Busy periods on the primary calendar in {session.timezone}. Check that a gap works for you.</p>
    <form className="controls" onSubmit={load}>
      <label>From <input type="date" value={start} onChange={event => setStart(event.target.value)} required /></label>
      <label>Until (exclusive) <input type="date" value={end} onChange={event => setEnd(event.target.value)} required /></label>
      <button disabled={pending}>Read calendar</button>
    </form>
    {pending && <p role="status">Checking calendar…</p>}
    {error && <p role="alert">{error}</p>}
    {calendar && <>
      <p>{calendar.start_date} to {calendar.end_date} (exclusive)</p>
      {calendar.busy === null
        ? <p role="status">Availability unknown ({calendar.error_code}).</p>
        : calendar.busy.length === 0
          ? <p>No busy periods returned.</p>
          : <ul>{calendar.busy.map(period => <li key={period.start}>
            {format.formatRange(new Date(period.start), new Date(period.end))}
          </li>)}</ul>}
      {calendar.fetched_at && <small>Checked {format.format(new Date(calendar.fetched_at))}</small>}
    </>}
  </section>
}
