import { useEffect, useState, type FormEvent } from 'react'
import { api, formatDate, offsetDate, write, type Metric, type ReferenceSettings, type RoutineMetric, type Session } from './api'

const LABELS: Record<Metric, string> = { steps: 'Daily steps', sleep: 'Main sleep' }

function GoalForm({ item, session }: { item: RoutineMetric; session: Session }) {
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
      setStatus(saved.goal === null ? 'Goal reset.' : 'Goal saved.')
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not save your goal.')
    } finally { setPending(false) }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (value !== '') void save(Number(value))
  }

  return <article className={`routine-card routine-card--${item.metric}`} aria-label={LABELS[item.metric]}>
    <div>
      <h3>{LABELS[item.metric]}</h3>
      <p className="usual-label">Your usual</p>
      {item.usual === null
        ? <p className="usual-empty">More history needed</p>
        : <output className="usual-value" aria-label="Your usual">{item.usual.toLocaleString()} <span>{item.unit}</span></output>}
      <p className="muted small">{item.usual === null
        ? `${item.usable_days} of ${item.required_days} days needed`
        : `Based on ${item.usable_days} recorded days`}</p>
      {item.source_status === 'unavailable' && <p className="warning small">Last refresh failed.</p>}
    </div>
    <form className="goal-form" onSubmit={submit}>
      <label>Your goal ({item.unit})
        <input type="number" step={1} min={item.metric === 'sleep' ? 1 : 0}
          max={item.metric === 'sleep' ? 1440 : 100000} value={value}
          onChange={event => setValue(event.target.value)} placeholder="Set a goal" required disabled={pending} />
      </label>
      <div className="goal-actions">
        <button className="secondary" disabled={pending} aria-label="Save goal">Save</button>
        <button className="plain" type="button" disabled={pending || savedGoal === null}
          aria-label="Reset goal" onClick={() => void save(null)}>Reset</button>
      </div>
      <div className="goal-feedback">
        {status && <p role="status">{status}</p>}
        {error && <p role="alert">{error}</p>}
      </div>
    </form>
  </article>
}

export function BaselinePanel({ session, healthRevision }: { session: Session; healthRevision: number }) {
  const [settings, setSettings] = useState<ReferenceSettings>()
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    void api<ReferenceSettings>('/baselines', { signal: controller.signal }).then(
      data => {
        setSettings(data)
        setError('')
      },
      problem => {
        if (!controller.signal.aborted) setError(problem.message)
      },
    )
    return () => controller.abort()
  }, [healthRevision])

  return <section className="baselines" aria-labelledby="baselines-title">
    <div className="section-heading">
      <h2 id="baselines-title">Baselines and goals</h2>
      {settings && <p className="muted small">Reference period · {formatDate(settings.start_date)} – {formatDate(offsetDate(settings.end_date, -1))}</p>}
    </div>
    {error && <p role="alert">{error}</p>}
    {!settings && !error && <p role="status">Loading baselines…</p>}
    {settings && <div className="metrics-grid">
      {settings.metrics.map(item => <GoalForm key={item.metric} item={item} session={session} />)}
    </div>}
  </section>
}
