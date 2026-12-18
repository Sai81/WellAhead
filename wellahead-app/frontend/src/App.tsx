import { useEffect, useState } from 'react'
import { api, formatDate, offsetDate, write, type CalendarBusy, type HealthDays, type Session } from './api'
import { CalendarPanel } from './CalendarPanel'
import { BaselinePanel } from './BaselinePanel'
import { RecordsPanel } from './RecordsPanel'
import { ReactiveView } from './reactive/ReactiveView'
import { ProactiveView } from './proactive/ProactiveView'
import { useUsualWindow } from './preferences'
import { ScenarioPicker } from './ScenarioPicker'
import { ProfileButton } from './feedback/preferences'

type View = 'dashboard' | 'reactive' | 'proactive'
const VIEWS: Record<string, View> = { '#back-on-track': 'reactive', '#look-ahead': 'proactive' }
const viewFromHash = (): View => VIEWS[location.hash] ?? 'dashboard'

function healthWindow(session: Session) {
  return { start_date: offsetDate(session.today, -21), end_date: session.today }
}

/** One of the small cards above the dashboard saying what data is in play. */
function SourceCard({ label, value, detail, dot }: {
  label: string; value: string; detail?: string; dot?: 'steps' | 'calendar'
}) {
  return <div className="source-card">
    {dot && <span className={`metric-dot metric-dot--${dot}`} aria-hidden="true" />}
    <div>
      <p className="source-label">{label}</p>
      <p className="source-value">{value}</p>
    </div>
    {detail && <span className="source-detail muted small">{detail}</span>}
  </div>
}

/** The span of days that actually carry a record, which is not the span we asked for. */
function recordedSpan(health?: HealthDays) {
  const recorded = health?.days.filter(day => day.steps !== null || day.sleep_minutes !== null) ?? []
  if (!recorded.length) return null
  return {
    from: recorded[0].date,
    to: recorded[recorded.length - 1].date,
    count: recorded.length,
    of: health?.days.length ?? 0,
  }
}

export function App() {
  const [session, setSession] = useState<Session>()
  const [health, setHealth] = useState<HealthDays>()
  const [error, setError] = useState(() => new URLSearchParams(location.search).has('connection')
    ? 'Google connection did not complete. Check your account and try again.' : '')
  const [pending, setPending] = useState(false)
  const [healthRevision, setHealthRevision] = useState(0)
  const [view, setView] = useState(viewFromHash)
  const [calendarRange, setCalendarRange] = useState<CalendarBusy>()
  // Bumped when the demo scenario changes, so every view reloads its data together.
  const [dataRevision, setDataRevision] = useState(0)
  const [usualDays, setUsualDays] = useUsualWindow()
  const span = recordedSpan(health)

  useEffect(() => {
    const onHashChange = () => setView(viewFromHash())
    addEventListener('hashchange', onHashChange)
    return () => removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const info = await api<Session>('/session')
        if (!active) return
        setSession(info)
        if (!info.connected) return
        const healthQuery = new URLSearchParams(healthWindow(info))
        const days = await api<HealthDays>('/health/days?' + healthQuery)
        if (active) setHealth(days)
      } catch (problem) {
        if (active) setError(problem instanceof Error ? problem.message : 'Could not load WellAhead.')
      }
    }
    void load()
    return () => { active = false }
  }, [dataRevision])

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
      setHealthRevision(revision => revision + 1)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Health refresh failed.')
    } finally { setPending(false) }
  }

  const permissions = session?.capabilities
  const fullyConnected = permissions?.steps && permissions.sleep && permissions.calendar && session?.can_refresh

  return <>
    <header className="topbar">
      <div className="topbar-inner">
        <a className="brand" href="/"><span className="brand-mark" aria-hidden="true" />WellAhead</a>
        {session?.connected && <nav className="view-nav" aria-label="Views">
          <a href="#" aria-current={view === 'dashboard' ? 'page' : undefined}>
            <svg className="view-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="7" height="7" rx="1.4" /><rect x="14" y="3" width="7" height="7" rx="1.4" />
              <rect x="3" y="14" width="7" height="7" rx="1.4" /><rect x="14" y="14" width="7" height="7" rx="1.4" />
            </svg>
            Dashboard
          </a>
          <a href="#back-on-track" aria-current={view === 'reactive' ? 'page' : undefined}>
            <svg className="view-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 11a9 9 0 1 1 2.6 6.4M3 11V5m0 6h6M12 7v5l3 2" />
            </svg>
            Back on track
          </a>
          <a href="#look-ahead" aria-current={view === 'proactive' ? 'page' : undefined}>
            <svg className="view-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="5" width="18" height="16" rx="2" /><path d="M7 3v4m10-4v4M3 10h18m-12 5h6m-3-3 3 3-3 3" />
            </svg>
            Look ahead
          </a>
        </nav>}
        {session?.mode === 'demo' && session.connected &&
          <ScenarioPicker session={session} onChanged={() => setDataRevision(revision => revision + 1)} />}
        {session?.connected && <ProfileButton session={session} />}
        {session?.mode === 'live' && session.connected && permissions && <details className="connection">
          <summary className="badge">
            <span className={fullyConnected ? 'connection-dot' : 'connection-dot attention'} aria-hidden="true" />
            {fullyConnected ? 'Google connected' : 'Google access'}
          </summary>
          <div className="connection-menu">
            <h2>Google connection</h2>
            <ul>
              <li>Steps <span>{permissions.steps ? 'Granted' : 'Missing'}</span></li>
              <li>Sleep <span>{permissions.sleep ? 'Granted' : 'Missing'}</span></li>
              <li>Calendar <span>{permissions.calendar ? 'Granted' : 'Missing'}</span></li>
              <li>Heart rate <span>{permissions.heart_rate ? 'Granted' : 'Optional'}</span></li>
            </ul>
            {!permissions.heart_rate && <p>Reconnect and allow heart rate to see your resting heart rate.</p>}
            {!session.can_refresh && <p>Reconnect to enable offline refresh.</p>}
            {session.google_configured && <button type="button" className="secondary" disabled={pending} onClick={connect}>Reconnect Google</button>}
          </div>
        </details>}
      </div>
    </header>
    <main>
      {view === 'reactive' && session?.connected ? <>
        <div className="dashboard-heading">
          <div>
            <h1>Back on track</h1>
            <p className="dashboard-date">Spot a change in your routine and plan a small way back.</p>
          </div>
        </div>
        <ReactiveView key={dataRevision} session={session} referenceDays={usualDays} />
      </> : view === 'proactive' && session?.connected ? <>
        <div className="dashboard-heading">
          <div>
            <h1>Look ahead</h1>
            <p className="dashboard-date">See which routines your next few days could squeeze, and plan around them.</p>
          </div>
        </div>
        <ProactiveView key={dataRevision} session={session} referenceDays={usualDays} />
      </> : <>
        <div className="dashboard-heading">
          <h1>Your routine</h1>
          {session?.connected && <div className="source-cards">
            <SourceCard label="Today"
              value={formatDate(session.today, { weekday: 'short', month: 'short', day: 'numeric' })} />
            <SourceCard label="Fitbit data" dot="steps"
              value={span ? `${formatDate(span.from)} – ${formatDate(span.to)}` : 'No records yet'}
              detail={span ? `${span.count}/${span.of}d` : undefined} />
            <SourceCard label="Calendar read" dot="calendar"
              value={calendarRange
                ? `${formatDate(calendarRange.start_date)} – ${formatDate(offsetDate(calendarRange.end_date, -1))}`
                : 'Reading…'} />
          </div>}
          {session?.mode === 'live' && session.connected &&
            <button type="button" disabled={pending || (!health && !error)} onClick={refreshHealth}>
              {pending ? 'Refreshing…' : 'Refresh health data'}
            </button>}
        </div>
        {error && <p className="dashboard-error" role="alert">{error}</p>}
        {!session && !error && <p role="status">Loading WellAhead…</p>}
        {session?.mode === 'live' && !session.connected && <section className="panel">
          <h2>Connect your Google account</h2>
          <p>Connect the account linked to Fitbit to see your steps, sleep, and calendar availability.</p>
          {session.google_configured
            ? <button disabled={pending} onClick={connect}>Connect Google</button>
            : <p>Google OAuth configuration is required for live access.</p>}
        </section>}
        {session?.connected && <div className="dashboard-body">
          <BaselinePanel key={dataRevision} session={session} healthRevision={healthRevision}
            days={usualDays} onDays={setUsualDays} />
          <div className="dashboard-main">
            <CalendarPanel key={dataRevision} session={session} onLoaded={setCalendarRange} />
            <RecordsPanel health={health} timezone={session.timezone} loadFailed={Boolean(error && !health)} />
          </div>
        </div>}
      </>}
    </main>
  </>
}
