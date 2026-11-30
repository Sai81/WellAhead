import { useEffect, useState, type FormEvent } from 'react'
import { api, offsetDate, write, type Metric, type ReferenceSettings, type RoutineMetric, type Session } from './api'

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

  return <article className="routine-card" aria-label={LABELS[item.metric]}>
    <h3>{LABELS[item.metric]}</h3>
    <p><strong>Your usual</strong><br />
      {item.usual === null
        ? <>Insufficient history. {item.usable_days} of {item.required_days} required days.</>
        : <output aria-label="Your usual">{item.usual.toLocaleString()} {item.unit}</output>}
    </p>
    {item.usual !== null && <small>{item.usable_days} recorded days in this reference window.</small>}
    {item.source_status === 'unavailable' && <p>The last refresh for this source failed.</p>}
    <form className="controls" onSubmit={submit}>
      <label>Your goal ({item.unit})
        <input type="number" step={1} min={item.metric === 'sleep' ? 1 : 0}
          max={item.metric === 'sleep' ? 1440 : 100000} value={value}
          onChange={event => setValue(event.target.value)} required disabled={pending} />
      </label>
      <button disabled={pending}>Save goal</button>
      <button className="secondary" type="button" disabled={pending || savedGoal === null}
        onClick={() => void save(null)}>Reset goal</button>
    </form>
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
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

  return <section aria-labelledby="baselines-title">
    <h2 id="baselines-title">Baselines and goals</h2>
    <p>Your usual value comes from earlier records. Your goal is a preference you can update anytime.</p>
    {error && <p role="alert">{error}</p>}
    {!settings && !error && <p role="status">Loading baselines…</p>}
    {settings && <>
      <p>Reference dates: {settings.start_date} through {offsetDate(settings.end_date, -1)}.</p>
      {settings.metrics.map(item => <GoalForm key={item.metric} item={item} session={session} />)}
    </>}
  </section>
}
