import { useEffect, useState, type FormEvent } from 'react'
import {
  api, formatDate, offsetDate, write,
  WINDOWS, type Metric, type ReferenceSettings, type RoutineMetric, type Session, type Window,
} from './api'
import { formatMetric } from './charts'

const LABELS: Record<Metric, string> = { steps: 'Daily steps', sleep: 'Main sleep' }
const UNIT_NOUN: Record<Metric, string> = { steps: 'days', sleep: 'nights' }

/** How far past the goal the meter can run, so beating a goal still reads as beating it. */
const OVERSHOOT = 1.15

function Meter({ item, goal }: { item: RoutineMetric; goal: number | null }) {
  if (item.usual === null || !goal) return null
  const ratio = Math.min(OVERSHOOT, item.usual / goal)
  return <div className="meter" aria-hidden="true">
    <div className={`meter-fill meter-fill--${item.metric}`} style={{ width: `${(ratio / OVERSHOOT) * 100}%` }} />
    <div className="meter-goal" style={{ left: `${(1 / OVERSHOOT) * 100}%` }} />
  </div>
}

function Baseline({ item, session }: { item: RoutineMetric; session: Session }) {
  const [value, setValue] = useState(item.goal?.toString() ?? '')
  const [savedGoal, setSavedGoal] = useState(item.goal)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  async function save(goal: number | null) {
    setPending(true)
    setError('')
    setStatus('')
    try {
      const saved = await write<{ metric: Metric; goal: number | null }>(
        '/goals/' + item.metric, goal === null ? 'DELETE' : 'PUT', session,
        goal === null ? undefined : { value: goal },
      )
      setValue(saved.goal?.toString() ?? '')
      setSavedGoal(saved.goal)
      setStatus(saved.goal === null
        ? 'Goal reset. Check-ins use your usual again.'
        : 'Goal saved. Check-ins now compare with it.')
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not save your goal.')
    } finally { setPending(false) }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (value !== '') void save(Number(value))
  }

  return <article className="baseline-row" aria-label={LABELS[item.metric]}>
    <div className="baseline-head">
      <span className={`metric-dot metric-dot--${item.metric}`} aria-hidden="true" />
      <h3>{LABELS[item.metric]}</h3>
      <span className="muted small">{item.usable_days} {UNIT_NOUN[item.metric]}</span>
    </div>
    <div className="baseline-figures">
      {item.usual === null
        ? <p className="usual-empty">More history needed — {item.usable_days} of {item.required_days} {UNIT_NOUN[item.metric]}</p>
        : <>
            <output className="usual-value" aria-label={`Your usual ${LABELS[item.metric]}`}>
              {formatMetric(item.usual, item.unit)}
            </output>
            <span className="muted small">usual</span>
            <span className="baseline-goal muted small">
              {/* savedGoal, not item.goal: item is what the page loaded with, before any save. */}
              {savedGoal ? `goal ${formatMetric(savedGoal, item.unit)}` : 'no goal set'}
            </span>
          </>}
    </div>
    <Meter item={item} goal={savedGoal} />
    {item.source_status === 'unavailable' && <p className="warning small">Last refresh failed.</p>}
    <form className="goal-form" onSubmit={submit}>
      <label>Goal ({item.unit})
        <input type="number" step={1} min={1}
          max={item.metric === 'sleep' ? 1440 : 100000} value={value}
          onChange={event => setValue(event.target.value)} placeholder="Set a goal" required disabled={pending} />
      </label>
      <div className="goal-actions">
        <button className="secondary" disabled={pending} aria-label={`Save ${LABELS[item.metric]} goal`}>Save</button>
        <button className="plain" type="button" disabled={pending || savedGoal === null}
          aria-label={`Reset ${LABELS[item.metric]} goal`} onClick={() => void save(null)}>Reset</button>
      </div>
      <div className="goal-feedback">
        {status && <p role="status">{status}</p>}
        {error && <p role="alert">{error}</p>}
      </div>
    </form>
  </article>
}

export function BaselinePanel({ session, healthRevision, days, onDays }: {
  session: Session
  healthRevision: number
  /** Shared with Back on track and Look ahead, so all three use the same usual. */
  days: Window
  onDays: (days: Window) => void
}) {
  const setDays = onDays
  const [settings, setSettings] = useState<ReferenceSettings>()
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    void api<ReferenceSettings>(`/baselines?days=${days}`, { signal: controller.signal }).then(
      data => {
        setSettings(data)
        setError('')
      },
      problem => {
        if (!controller.signal.aborted) setError(problem.message)
      },
    )
    return () => controller.abort()
  }, [healthRevision, days])

  return <section className="panel baselines-panel" aria-labelledby="baselines-title">
    <div className="section-heading">
      <div>
        <h2 id="baselines-title">Baselines and goals</h2>
        <p className="muted small">
          Your usual is the average of the last {days} recorded days. The goal is yours to set;
          when you set one, Back on track and Look ahead compare with it instead.
          Both also use the window you pick here.
        </p>
      </div>
      <div className="window-toggle" role="group" aria-label="Reference window">
        {WINDOWS.map(choice => <button key={choice} type="button" className="window-option"
          aria-pressed={days === choice} onClick={() => setDays(choice)}>{choice}d</button>)}
      </div>
    </div>
    {settings && <p className="muted small reference-range">
      Reference period · {formatDate(settings.start_date)} – {formatDate(offsetDate(settings.end_date, -1))}
    </p>}
    {error && <p role="alert">{error}</p>}
    {!settings && !error && <p role="status">Loading baselines…</p>}
    {settings && <div className="baseline-scroll" tabIndex={0} role="region" aria-label="Baselines">
      {settings.metrics.map(item => <Baseline key={item.metric} item={item} session={session} />)}
    </div>}
  </section>
}
