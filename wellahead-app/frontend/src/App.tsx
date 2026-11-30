import { useEffect, useState } from 'react'
import { api, offsetDate, write, type CalendarBusy, type HealthDays, type Session } from './api'

function healthWindow(session: Session) {
  return { start_date: offsetDate(session.today, -21), end_date: session.today }
}

export function App() {
  const [session, setSession] = useState<Session>()
  const [health, setHealth] = useState<HealthDays>()
  const [calendar, setCalendar] = useState<CalendarBusy>()
  const [error, setError] = useState(() => new URLSearchParams(location.search).has('connection')
    ? 'Google connection did not complete. Check your account and try again.' : '')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const info = await api<Session>('/session')
        if (!active) return
        setSession(info)
        if (!info.connected) return
        const healthQuery = new URLSearchParams(healthWindow(info))
        const calendarQuery = new URLSearchParams({
          start_date: info.today, end_date: offsetDate(info.today, 4), timezone: info.timezone,
        })
        const days = await api<HealthDays>('/health/days?' + healthQuery)
        if (active) setHealth(days)
        if (info.mode === 'demo') {
          const busy = await api<CalendarBusy>('/calendar/busy?' + calendarQuery)
          if (active) setCalendar(busy)
        }
      } catch (problem) {
        if (active) setError(problem instanceof Error ? problem.message : 'Could not load WellAhead.')
      }
    }
    void load()
    return () => { active = false }
  }, [])

  async function connect() {
    if (!session) return
    setPending(true)
    setError('')
    try {
      const { authorization_url } = await write<{ authorization_url: string }>('/google/connect', 'POST', session)
      location.assign(authorization_url)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Google connection failed.')
      setPending(false)
    }
  }

  async function refreshHealth() {
    if (!session) return
    setPending(true)
    setError('')
    try {
      setHealth(await write<HealthDays>('/health/refresh', 'POST', session, healthWindow(session)))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Health refresh failed.')
    } finally { setPending(false) }
  }

  return <main>
    <header>
      <a className="brand" href="/">WellAhead</a>
      {session?.mode === 'demo' && <span className="badge">Synthetic demo data</span>}
    </header>
    <h1>Your routine</h1>
    <p className="lead">Review recorded activity, sleep, and calendar availability.</p>
    {error && <p role="alert">{error}</p>}
    {!session && !error && <p role="status">Loading WellAhead…</p>}
    {session?.mode === 'live' && <section>
      <h2>Google connection</h2>
      <p>{session.connected
        ? `Steps permission: ${session.capabilities.steps ? 'granted' : 'missing'}. Sleep permission: ${session.capabilities.sleep ? 'granted' : 'missing'}.`
        : 'Connect an authorized Google account to retrieve your records.'}</p>
      {session.connected && !session.can_refresh && <p>Reconnect to grant offline refresh access.</p>}
      {session.google_configured
        ? <button disabled={pending} onClick={connect}>{session.connected ? 'Reconnect Google' : 'Connect Google'}</button>
        : <p>Google OAuth configuration is required for live access.</p>}
    </section>}
    {health && <section>
      <h2>Recent records</h2>
      <p>Steps: {health.streams.steps.usable_days} recorded days. Sleep: {health.streams.sleep.usable_days} recorded nights.</p>
      {session?.mode === 'live' && <button disabled={pending} onClick={refreshHealth}>Refresh health data</button>}
      {health.streams.steps.status === 'unavailable' && <p>Steps refresh failed ({health.streams.steps.error_code}). Saved records are shown.</p>}
      {health.streams.sleep.status === 'unavailable' && <p>Sleep refresh failed ({health.streams.sleep.error_code}). Saved records are shown.</p>}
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
