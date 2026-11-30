import { useEffect, useState } from 'react'
import { api, offsetDate, type CalendarBusy, type HealthDays, type Session } from './api'

export function App() {
  const [session, setSession] = useState<Session>()
  const [health, setHealth] = useState<HealthDays>()
  const [calendar, setCalendar] = useState<CalendarBusy>()
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const info = await api<Session>('/session')
        if (!active) return
        setSession(info)
        if (!info.connected) return
        const healthQuery = new URLSearchParams({
          start_date: offsetDate(info.today, -21), end_date: info.today,
        })
        const calendarQuery = new URLSearchParams({
          start_date: info.today, end_date: offsetDate(info.today, 4), timezone: info.timezone,
        })
        const [days, busy] = await Promise.all([
          api<HealthDays>('/health/days?' + healthQuery),
          api<CalendarBusy>('/calendar/busy?' + calendarQuery),
        ])
        if (active) { setHealth(days); setCalendar(busy) }
      } catch (problem) {
        if (active) setError(problem instanceof Error ? problem.message : 'Could not load WellAhead.')
      }
    }
    void load()
    return () => { active = false }
  }, [])

  return <main>
    <header>
      <a className="brand" href="/">WellAhead</a>
      {session?.mode === 'demo' && <span className="badge">Synthetic demo data</span>}
    </header>
    <h1>Your routine</h1>
    <p className="lead">Review recorded activity, sleep, and calendar availability.</p>
    {error && <p role="alert">{error}</p>}
    {!session && !error && <p role="status">Loading WellAhead…</p>}
    {session && !session.connected && <section><h2>Google connection</h2><p>Google is disconnected.</p></section>}
    {health && <section>
      <h2>Recent records</h2>
      <table>
        <thead><tr><th scope="col">Date</th><th scope="col">Steps</th><th scope="col">Sleep (minutes)</th></tr></thead>
        <tbody>{[...health.days].reverse().map(day => <tr key={day.date}>
          <th scope="row">{day.date}</th>
          <td>{day.steps?.toLocaleString() ?? 'No record'}</td>
          <td>{day.sleep_minutes ?? 'No record'}</td>
        </tr>)}</tbody>
      </table>
    </section>}
    {calendar && <section>
      <h2>Calendar availability</h2>
      {calendar.busy === null ? <p>Availability unknown.</p> : calendar.busy.length === 0
        ? <p>No busy periods returned.</p>
        : <ul>{calendar.busy.map(period => <li key={period.start}>{period.start.slice(0, 10)} · {period.start.slice(11, 16)}–{period.end.slice(11, 16)} ({calendar.timezone})</li>)}</ul>}
    </section>}
  </main>
}
