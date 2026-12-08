import { useEffect, useState } from 'react'
import { api, write, type Session } from '../api'
import { itemWhen } from '../reactive/format'
import type { PlanItem } from '../reactive/types'

type Outcome = 'done' | 'skipped' | 'did_not_fit'

export type CheckIn = {
  journey: 'reactive' | 'proactive'
  session_id: string
  follow_up_at: string
  due: boolean
  items: PlanItem[]
}

const OUTCOMES: { id: Outcome; label: string }[] = [
  { id: 'done', label: 'Did it' },
  { id: 'skipped', label: 'Skipped it' },
  { id: 'did_not_fit', label: 'Didn’t fit after all' },
]

/** Started plans waiting for "How did it go?". Reloads whenever `refreshKey` changes. */
export function CheckIns({ session, refreshKey }: { session: Session; refreshKey: string }) {
  const [checkins, setCheckins] = useState<CheckIn[]>([])

  useEffect(() => {
    api<{ checkins: CheckIn[] }>('/feedback/checkins')
      .then(res => setCheckins(res.checkins))
      .catch(() => setCheckins([]))
  }, [refreshKey])

  // Real check-ins wait for the follow-up time. Demo mode shows them early for testing.
  const shown = checkins.filter(c => c.due || session.mode === 'demo')
  return <>{shown.map(c => <CheckInCard key={c.session_id} checkin={c} session={session} />)}</>
}

export function CheckInCard({ checkin, session }: { checkin: CheckIn; session: Session }) {
  const [answers, setAnswers] = useState<Record<string, Outcome>>({})
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [phase, setPhase] = useState<'answering' | 'saving' | 'saved'>('answering')
  const [problem, setProblem] = useState<string | null>(null)
  const ready = checkin.items.every(i => answers[i.id])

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
      setPhase('saved')
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not save your check-in.')
      setPhase('answering')
    }
  }

  if (phase === 'saved') {
    const done = checkin.items.filter(i => answers[i.id] === 'done').length
    return <article className="panel rx-card" aria-label="Plan check-in">
      <p className="rx-started" role="status">
        Thanks — saved. You did {done} of {checkin.items.length}. This helps the next plan fit your days better.
      </p>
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
          {answers[item.id] && answers[item.id] !== 'done' && <label className="small">What got in the way? (optional)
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
