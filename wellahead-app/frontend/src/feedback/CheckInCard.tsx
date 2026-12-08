import { useEffect, useState } from 'react'
import { api, write, type Session } from '../api'
import { itemWhen } from '../reactive/format'
import type { PlanItem } from '../reactive/types'
import './feedback.css'

type Outcome = 'done' | 'skipped' | 'did_not_fit'

export type CheckIn = {
  journey: 'reactive' | 'proactive'
  session_id: string
  follow_up_at: string
  due: boolean
  items: PlanItem[]
}

type Option = { id: string; label: string }
type Barrier = Option & { com_b: string; reflection: string; question: string; options: Option[] }
export type Catalog = {
  opening: string
  barriers: Barrier[]
  done: { reflection: string; question: string; options: Option[] }
}

type Suggestion = {
  title: string; date: string; start: string | null; end: string | null; minutes: number
  if_then: string; backup: string | null; fit: 'fits' | 'unknown' | 'no_slot' | 'flexible'
}
type Reflection = {
  reflection_id: string
  com_b: string | null
  technique: { code: string; name: string } | null
  message: string
  suggestion: Suggestion | null
}

const OUTCOMES: { id: Outcome; label: string }[] = [
  { id: 'done', label: 'Did it' },
  { id: 'skipped', label: 'Skipped it' },
  { id: 'did_not_fit', label: 'Didn’t fit after all' },
]

const FIT_NOTE: Record<Suggestion['fit'], string> = {
  fits: 'Checked against your calendar: that time is free.',
  unknown: 'I couldn’t read your calendar, so check this time works for you.',
  no_slot: 'I couldn’t find a free time in the next 3 days. Pick one that works for you.',
  flexible: '',
}

const COM_B: Record<string, string> = {
  capability: 'capability', opportunity: 'opportunity', motivation: 'motivation',
}

function problemText(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback
}

/** Started plans waiting for "How did it go?". Reloads whenever `refreshKey` changes. */
export function CheckIns({ session, refreshKey }: { session: Session; refreshKey: string }) {
  const [checkins, setCheckins] = useState<CheckIn[]>([])
  const [catalog, setCatalog] = useState<Catalog | null>(null)

  useEffect(() => {
    api<{ checkins: CheckIn[] }>('/feedback/checkins')
      .then(res => setCheckins(res.checkins))
      .catch(() => setCheckins([]))
  }, [refreshKey])

  useEffect(() => {
    api<Catalog>('/feedback/questions').then(setCatalog).catch(() => setCatalog(null))
  }, [])

  // Real check-ins wait for the follow-up time. Demo mode shows them early for testing.
  const shown = checkins.filter(c => c.due || session.mode === 'demo')
  return <>{shown.map(c =>
    <CheckInCard key={c.session_id} checkin={c} session={session} catalog={catalog} />)}</>
}

export function CheckInCard({ checkin, session, catalog }:
  { checkin: CheckIn; session: Session; catalog: Catalog | null }) {
  const [answers, setAnswers] = useState<Record<string, Outcome>>({})
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [phase, setPhase] = useState<'answering' | 'saving' | 'reflecting' | 'finished'>('answering')
  const [step, setStep] = useState(0)
  const [kept, setKept] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const ready = checkin.items.every(i => answers[i.id])
  const done = checkin.items.filter(i => answers[i.id] === 'done').length

  async function submit() {
    setPhase('saving')
    setProblem(null)
    try {
      await write('/feedback/outcomes', 'POST', session, {
        journey: checkin.journey,
        session_id: checkin.session_id,
        outcomes: checkin.items.map(i => ({
          item_id: i.id, outcome: answers[i.id], note: notes[i.id]?.trim() || undefined,
        })),
      })
      setPhase(catalog ? 'reflecting' : 'finished')
    } catch (error) {
      setProblem(problemText(error, 'Could not save your check-in.'))
      setPhase('answering')
    }
  }

  function next(keptIt: boolean) {
    if (keptIt) setKept(k => k + 1)
    if (step + 1 < checkin.items.length) setStep(step + 1)
    else setPhase('finished')
  }

  if (phase === 'finished') {
    return <article className="panel rx-card" aria-label="Plan check-in">
      <p className="rx-started" role="status">
        Thanks — saved. You did {done} of {checkin.items.length}.
        {kept > 0 && ` ${kept} ${kept === 1 ? 'idea' : 'ideas'} kept for your next plan.`}
      </p>
    </article>
  }

  if (phase === 'reflecting' && catalog) {
    const item = checkin.items[step]
    const missed = checkin.items.some(i => answers[i.id] !== 'done')
    return <article className="panel rx-card rx-plan" aria-labelledby={`ci-${checkin.session_id}`}>
      <div className="section-heading">
        <h2 id={`ci-${checkin.session_id}`}>Shaping your next plan</h2>
        <p className="muted small">{step + 1} of {checkin.items.length}</p>
      </div>
      {missed && step === 0 && <p className="fb-opening">{catalog.opening}</p>}
      <ReflectItem key={item.id} item={item} outcome={answers[item.id]} catalog={catalog}
        checkin={checkin} session={session} onNext={next} />
    </article>
  }

  return <article className="panel rx-card rx-plan" aria-labelledby={`ci-${checkin.session_id}`}>
    <div className="section-heading">
      <h2 id={`ci-${checkin.session_id}`}>How did your plan go?</h2>
      {!checkin.due && <p className="muted small">Demo: shown before the check-in time</p>}
    </div>
    <ul className="rx-items">
      {checkin.items.map(item => {
        const when = itemWhen(item, session.today, session.timezone)
        return <li key={item.id} className="rx-item" aria-label={item.title}>
          <div className="rx-item-row">
            <div className="rx-when"><strong>{when.day}</strong><span>{when.time}</span></div>
            <div className="rx-what"><h3>{item.title}</h3></div>
          </div>
          <div className="rx-reasons" role="group" aria-label={`How ${item.title} went`}>
            {OUTCOMES.map(o => <button key={o.id} type="button" aria-pressed={answers[item.id] === o.id}
              className={`rx-chip rx-small${answers[item.id] === o.id ? ' rx-on' : ''}`}
              disabled={phase === 'saving'}
              onClick={() => setAnswers({ ...answers, [item.id]: o.id })}>{o.label}</button>)}
          </div>
          {answers[item.id] && answers[item.id] !== 'done' && <label className="small">Anything else to note? (optional)
            <input type="text" maxLength={280} value={notes[item.id] ?? ''} disabled={phase === 'saving'}
              onChange={event => setNotes({ ...notes, [item.id]: event.target.value })} />
          </label>}
        </li>
      })}
    </ul>
    {problem && <p className="warning small" role="alert">{problem}</p>}
    <div className="rx-start">
      <button type="button" className="rx-primary" disabled={!ready || phase === 'saving'} onClick={submit}>
        {phase === 'saving' ? 'Saving…' : 'Save check-in'}
      </button>
      {!ready && <span className="muted small">Answer each item first.</span>}
    </div>
  </article>
}

/** One item: (barrier question →) reflection + follow-up question → tailored suggestion. */
function ReflectItem({ item, outcome, catalog, checkin, session, onNext }: {
  item: PlanItem; outcome: Outcome; catalog: Catalog; checkin: CheckIn; session: Session
  onNext: (kept: boolean) => void
}) {
  const isDone = outcome === 'done'
  const [barrierId, setBarrierId] = useState<string | null>(isDone ? 'done' : null)
  const [answer, setAnswer] = useState<string | null>(null)
  const [result, setResult] = useState<Reflection | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const barrier = catalog.barriers.find(b => b.id === barrierId)
  const followUp = isDone ? catalog.done : barrier

  async function choose(optionId: string) {
    setAnswer(optionId)
    setBusy(true)
    setProblem(null)
    try {
      setResult(await write<Reflection>('/feedback/reflect', 'POST', session, {
        journey: checkin.journey, session_id: checkin.session_id, item_id: item.id,
        barrier: barrierId, answer: optionId,
      }))
    } catch (error) {
      setProblem(problemText(error, 'Could not save that answer.'))
      setAnswer(null)
    } finally {
      setBusy(false)
    }
  }

  async function decide(decision: 'kept' | 'dismissed') {
    if (!result) return
    setBusy(true)
    try {
      await write(`/feedback/suggestions/${result.reflection_id}/decision`, 'POST', session, { decision })
      onNext(decision === 'kept')
    } catch (error) {
      setProblem(problemText(error, 'Could not save that choice.'))
      setBusy(false)
    }
  }

  const when = result?.suggestion?.start
    ? itemWhen({ ...item, ...result.suggestion, repeat: 'once' } as PlanItem, session.today, session.timezone)
    : null

  return <section className="fb-item" aria-label={`Reflect on ${item.title}`}>
    <p className="fb-item-title"><strong>{item.title}</strong>
      <span className="muted small"> · {OUTCOMES.find(o => o.id === outcome)?.label}</span></p>

    {!isDone && <div className="fb-question">
      <h3>What got in the way of “{item.title}”?</h3>
      <div className="rx-chips" role="group" aria-label="What got in the way">
        {catalog.barriers.map(b => <button key={b.id} type="button" aria-pressed={barrierId === b.id}
          className={`rx-chip rx-small${barrierId === b.id ? ' rx-on' : ''}`}
          disabled={busy || Boolean(result)}
          onClick={() => { setBarrierId(b.id); setAnswer(null) }}>{b.label}</button>)}
      </div>
    </div>}

    {followUp && <div className="fb-question">
      <p className="fb-reflection">{isDone ? catalog.done.reflection : barrier?.reflection}</p>
      <h3>{followUp.question}</h3>
      <div className="rx-chips" role="group" aria-label={followUp.question}>
        {followUp.options.map(o => <button key={o.id} type="button" aria-pressed={answer === o.id}
          className={`rx-chip rx-small${answer === o.id ? ' rx-on' : ''}`}
          disabled={busy || Boolean(result)} onClick={() => choose(o.id)}>{o.label}</button>)}
      </div>
    </div>}

    {result && !result.suggestion && <div className="fb-suggestion">
      <p>{result.message}</p>
      <div className="rx-start"><button type="button" className="rx-primary" onClick={() => onNext(false)}>Next</button></div>
    </div>}

    {result?.suggestion && <div className="fb-suggestion" aria-label="Suggestion for your next plan">
      <p className="muted small">For your next plan</p>
      <h3>{result.suggestion.title}</h3>
      {when && <p className="small">{when.day}, {when.time}</p>}
      <p className="fb-if-then">{result.suggestion.if_then}</p>
      {result.suggestion.backup && <p className="small">Backup plan: {result.suggestion.backup}</p>}
      {FIT_NOTE[result.suggestion.fit] && <p className="muted small">{FIT_NOTE[result.suggestion.fit]}</p>}
      {result.technique && <p className="fb-tag">
        Based on: {result.technique.name} (BCT {result.technique.code})
        {result.com_b && ` · Barrier type: ${COM_B[result.com_b] ?? result.com_b}`}
      </p>}
      <div className="rx-start">
        <button type="button" className="rx-primary" disabled={busy} onClick={() => decide('kept')}>Keep for next plan</button>
        <button type="button" className="rx-chip" disabled={busy} onClick={() => decide('dismissed')}>Not for me</button>
      </div>
    </div>}

    {problem && <p className="warning small" role="alert">{problem}</p>}
  </section>
}
