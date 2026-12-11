import { useEffect, useRef, useState } from 'react'
import { api, write, type Session } from '../api'
import { itemWhen } from '../reactive/format'
import { PREFERENCES_CHANGED, lowerFirst, type SavedPreference } from './preferences'
import type { PlanItem } from '../reactive/types'
import './feedback.css'

type Outcome = 'done' | 'skipped' | 'did_not_fit'

/** Where a timed item sat, and the saved preference each "how often" answer would change. */
type Timing = { window: string; weekday: string; conflicts: { weekday: string | null; daily: string | null } }
type CheckInItem = PlanItem & { timing?: Timing | null }

export type CheckIn = {
  journey: 'reactive' | 'proactive'
  session_id: string
  follow_up_at: string
  due: boolean
  items: CheckInItem[]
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
  item_id: string
  com_b: string | null
  technique: { code: string; name: string } | null
  message: string
  suggestion: Suggestion | null
  saved_preferences?: SavedPreference[]  // from "Does that come up a lot?"
}
type Decision = 'kept' | 'dismissed'

const OUTCOMES: { id: Outcome; label: string }[] = [
  { id: 'done', label: 'Did it' },
  { id: 'skipped', label: 'Didn’t do it' },  // one "missed" choice; the reasons come next
]

const FIT_NOTE: Record<Suggestion['fit'], string> = {
  fits: 'Checked against your calendar: that time is free.',
  unknown: 'I couldn’t read your calendar, so check this time works for you.',
  no_slot: 'I couldn’t find a free time in the next 3 days. Pick one that works for you.',
  flexible: '',
}

function omit<T>(record: Record<string, T>, key: string): Record<string, T> {
  const copy = { ...record }
  delete copy[key]
  return copy
}

function problemText(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback
}

/**
 * "How did the previous plan go?" for one screen's started plans (`journey`), shown at the
 * bottom of that screen. Reloads whenever `refreshKey` changes.
 */
export function CheckIns({ session, refreshKey, journey, exclude }: {
  session: Session; refreshKey: string; journey: 'reactive' | 'proactive'
  exclude?: string | null  // the plan from the run on screen (outside demo mode it waits for the next run)
}) {
  const [checkins, setCheckins] = useState<CheckIn[]>([])
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  // Sessions whose card has nothing left in it but "Thanks — saved". A ref rather than state:
  // the effect below reads it on a restart and must see the latest set, not the one captured
  // when it last ran.
  const done = useRef<Set<string>>(new Set())

  useEffect(() => {
    // A new run clears the acknowledgements of runs the student has already finished with:
    // "Thanks — saved" sitting above a fresh check-in is noise. A card still offering
    // suggestions stays, because those are the student's to act on and a new run doesn't
    // withdraw them.
    // (Back on track's new run is 'diagnosing', Look ahead's is 'looking'.)
    const restarted = refreshKey === 'diagnosing' || refreshKey === 'looking'
    const keep = (list: CheckIn[]) =>
      restarted ? list.filter(c => !done.current.has(c.session_id)) : list
    if (restarted) setCheckins(keep)
    api<{ checkins: CheckIn[] }>(`/feedback/checkins?journey=${journey}`)
      // The server drops a plan once its outcomes are saved, so what it returns is whatever is
      // still open; cards already on screen are kept so part-finished work isn't lost.
      .then(res => setCheckins(current => {
        const latest = new Map(res.checkins.map(c => [c.session_id, c]))
        const added = res.checkins.filter(c => !current.some(old => old.session_id === c.session_id))
        return [...added, ...keep(current).map(c => latest.get(c.session_id) ?? c)]
      }))
      .catch(() => undefined)  // keep what is already shown
  }, [refreshKey, journey])

  useEffect(() => {
    api<Catalog>('/feedback/questions').then(setCatalog).catch(() => setCatalog(null))
  }, [])

  // Real check-ins wait for the follow-up time. Demo mode shows them early for testing.
  // Demo mode shows them straight away, even for the plan just started, so they can be tried.
  const demo = session.mode === 'demo'
  const shown = checkins.filter(c => (c.due || demo) && (demo || c.session_id !== exclude))
  return <>{shown.map(c =>
    <CheckInCard key={c.session_id} checkin={c} session={session} catalog={catalog}
      onDone={() => done.current.add(c.session_id)} />)}</>
}

/**
 * The check-in. Picking "Didn't do it" opens the barrier question for that item
 * straight away; the follow-up question appears once a barrier is picked. Saving stores the
 * outcomes, then turns each item's answers into a suggestion to keep or dismiss.
 */
export function CheckInCard({ checkin, session, catalog, onDone }:
  { checkin: CheckIn; session: Session; catalog: Catalog | null
    /** Called once this card has nothing left to act on, so a new run can clear it. */
    onDone?: () => void }) {
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({})
  const [barriers, setBarriers] = useState<Record<string, string>>({})
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [phase, setPhase] = useState<'answering' | 'saving' | 'suggestions' | 'finished'>('answering')

  // Reported from an effect, not from the branch below: telling the parent during render
  // would be a side effect in render.
  useEffect(() => { if (phase === 'finished') onDone?.() }, [phase])

  const [outcomesSaved, setOutcomesSaved] = useState(false)
  const [results, setResults] = useState<Record<string, Reflection>>({})
  const [decisions, setDecisions] = useState<Record<string, Decision>>({})
  const [problem, setProblem] = useState<string | null>(null)
  const [safety, setSafety] = useState<string | null>(null)
  const [learned, setLearned] = useState<SavedPreference[]>([])

  const missed =(id: string) => outcomes[id] !== undefined && outcomes[id] !== 'done'
  // Missed items need both questions answered when the catalog loaded. Done items: optional.
  const itemReady = (id: string) =>
    outcomes[id] !== undefined && (!missed(id) || !catalog || Boolean(barriers[id] && answers[id]))
  const ready = checkin.items.every(i => itemReady(i.id))
  const anyMissed = checkin.items.some(i => missed(i.id))
  const done = checkin.items.filter(i => outcomes[i.id] === 'done').length
  const kept = Object.values(decisions).filter(d => d === 'kept').length

  function pickOutcome(id: string, outcome: Outcome) {
    setOutcomes({ ...outcomes, [id]: outcome })
    setBarriers(current => omit(current, id))
    setAnswers(current => omit(current, id))
  }

  function pickBarrier(id: string, barrier: string) {
    setBarriers({ ...barriers, [id]: barrier })
    setAnswers(current => omit(current, id))
  }

  function toggleAnswer(id: string, answer: string) {
    setAnswers(current => current[id] === answer && !missed(id)
      ? omit(current, id)  // the optional done-item question can be unselected
      : { ...current, [id]: answer })
  }

  async function submit() {
    setPhase('saving')
    setProblem(null)
    try {
      if (!outcomesSaved) {
        const saved = await write<{ status: 'saved' | 'safety'; message?: string; learned?: SavedPreference[] }>(
          '/feedback/outcomes', 'POST', session, {
            journey: checkin.journey,
            session_id: checkin.session_id,
            outcomes: checkin.items.map(i => ({
              item_id: i.id, outcome: outcomes[i.id], note: notes[i.id]?.trim() || undefined,
            })),
          })
        if (saved.status === 'safety') return setSafety(saved.message ?? '')
        setOutcomesSaved(true)
        setLearned(saved.learned ?? [])
        if (saved.learned?.length) window.dispatchEvent(new Event(PREFERENCES_CHANGED))
      }
      const collected = { ...results }
      for (const item of checkin.items) {
        if (collected[item.id] || !answers[item.id]) continue
        collected[item.id] = await write<Reflection>('/feedback/reflect', 'POST', session, {
          journey: checkin.journey, session_id: checkin.session_id, item_id: item.id,
          barrier: missed(item.id) ? barriers[item.id] : 'done', answer: answers[item.id],
        })
        setResults({ ...collected })
        if (collected[item.id].saved_preferences?.length) window.dispatchEvent(new Event(PREFERENCES_CHANGED))
      }
      setPhase(Object.keys(collected).length ? 'suggestions' : 'finished')
    } catch (error) {
      setProblem(problemText(error, 'Could not save your check-in.'))
      setPhase('answering')
    }
  }

  async function decide(result: Reflection, decision: Decision) {
    setProblem(null)
    try {
      await write(`/feedback/suggestions/${result.reflection_id}/decision`, 'POST', session, { decision })
      setDecisions(current => ({ ...current, [result.reflection_id]: decision }))
    } catch (error) {
      setProblem(problemText(error, 'Could not save that choice.'))
    }
  }

  if (safety !== null) {
    return <article className="panel rx-notice rx-safety" role="alert">
      <h2>Let’s pause the routine plan</h2>
      <p>{safety}</p>
    </article>
  }

  if (phase === 'finished') {
    return <article className="panel rx-card" aria-label="Plan check-in">
      <p className="rx-started" role="status">
        Thanks — saved. You did {done} of {checkin.items.length}.
        {kept > 0 && ` ${kept} ${kept === 1 ? 'idea' : 'ideas'} to try.`}
      </p>
      <Learned learned={learned} />
    </article>
  }

  if (phase === 'suggestions') {
    const list = checkin.items.map(i => results[i.id]).filter(Boolean)
    const allDecided = list.every(r => !r.suggestion || decisions[r.reflection_id])
    return <article className="panel rx-card rx-plan" aria-labelledby={`ci-${checkin.session_id}`}>
      <div className="section-heading">
        <h2 id={`ci-${checkin.session_id}`}>Ideas to try next</h2>
      </div>
      <ul className="rx-items">
        {list.map(r => <li key={r.reflection_id}>
          <SuggestionCard result={r} session={session} decision={decisions[r.reflection_id]}
            onDecide={d => decide(r, d)} />
        </li>)}
      </ul>
      <Learned learned={learned} />
      {problem && <p className="warning small" role="alert">{problem}</p>}
      <div className="rx-start">
        <button type="button" className="rx-primary" disabled={!allDecided}
          onClick={() => setPhase('finished')}>Finish check-in</button>
        {!allDecided && <span className="muted small">Keep or skip each idea first.</span>}
      </div>
    </article>
  }

  const locked = phase === 'saving' || outcomesSaved
  return <article className="panel rx-card rx-plan" aria-labelledby={`ci-${checkin.session_id}`}>
    <div className="section-heading">
      <h2 id={`ci-${checkin.session_id}`}>How did the previous plan go?</h2>
      {!checkin.due && <p className="muted small">Demo: shown before the check-in time</p>}
    </div>
    {anyMissed && catalog && <p className="fb-opening">{catalog.opening}</p>}
    <ul className="rx-items">
      {checkin.items.map(item => {
        const when = itemWhen(item, session.today, session.timezone)
        const barrier = catalog?.barriers.find(b => b.id === barriers[item.id])
        return <li key={item.id} className="rx-item" aria-label={item.title}>
          <div className="rx-item-row">
            <div className="rx-when"><strong>{when.day}</strong><span>{when.time}</span></div>
            <div className="rx-what"><h3>{item.title}</h3></div>
          </div>
          <div className="rx-reasons" role="group" aria-label={`How ${item.title} went`}>
            {OUTCOMES.map(o => <button key={o.id} type="button" aria-pressed={outcomes[item.id] === o.id}
              className={`rx-chip rx-small${outcomes[item.id] === o.id ? ' rx-on' : ''}`}
              disabled={locked} onClick={() => pickOutcome(item.id, o.id)}>{o.label}</button>)}
          </div>

          {missed(item.id) && catalog && <div className="fb-question">
            <h4>What got in the way?</h4>
            <div className="rx-chips" role="group" aria-label={`What got in the way of ${item.title}`}>
              {catalog.barriers.map(b => <button key={b.id} type="button" aria-pressed={barriers[item.id] === b.id}
                className={`rx-chip rx-small${barriers[item.id] === b.id ? ' rx-on' : ''}`}
                disabled={locked} onClick={() => pickBarrier(item.id, b.id)}>{b.label}</button>)}
            </div>
          </div>}

          {missed(item.id) && barrier && <FollowUp reflection={barrier.reflection} question={barrier.question}
            options={withWeekday(barrier.options, item)} selected={answers[item.id]} disabled={locked}
            onPick={answer => toggleAnswer(item.id, answer)} />}
          {missed(item.id) && <ChangeWarning item={item} answer={answers[item.id]} />}

          {outcomes[item.id] === 'done' && catalog && <FollowUp reflection={catalog.done.reflection}
            question={`${catalog.done.question} (optional)`} options={catalog.done.options}
            selected={answers[item.id]} disabled={locked} onPick={answer => toggleAnswer(item.id, answer)} />}

          {missed(item.id) && <label className="small">Anything else to note? (optional)
            <input type="text" maxLength={280} value={notes[item.id] ?? ''} disabled={locked}
              onChange={event => setNotes({ ...notes, [item.id]: event.target.value })} />
          </label>}
        </li>
      })}
    </ul>
    {problem && <p className="warning small" role="alert">{problem}</p>}
    <div className="rx-start">
      <button type="button" className="rx-primary" disabled={!ready || phase === 'saving'} onClick={submit}>
        {phase === 'saving' ? 'Saving…' : outcomesSaved ? 'Try again' : 'Save check-in'}
      </button>
      {!ready && <span className="muted small">Answer each item first.</span>}
    </div>
  </article>
}

function FollowUp({ reflection, question, options, selected, disabled, onPick }: {
  reflection: string; question: string; options: Option[]; selected?: string; disabled: boolean
  onPick: (answer: string) => void
}) {
  return <div className="fb-question">
    <p className="fb-reflection">{reflection}</p>
    <h4>{question}</h4>
    <div className="rx-chips" role="group" aria-label={question}>
      {options.map(o => <button key={o.id} type="button" aria-pressed={selected === o.id}
        className={`rx-chip rx-small${selected === o.id ? ' rx-on' : ''}`}
        disabled={disabled} onClick={() => onPick(o.id)}>{o.label}</button>)}
    </div>
  </div>
}

const WEEKDAY = new Intl.DateTimeFormat('en-US', { weekday: 'long', timeZone: 'UTC' })

/** "Most {weekday}s" becomes "Most Tuesdays" for the item's own day. */
function withWeekday(options: Option[], item: CheckInItem): Option[] {
  const day = item.timing?.weekday
    ? item.timing.weekday[0].toUpperCase() + item.timing.weekday.slice(1)
    : WEEKDAY.format(new Date(`${item.date}T12:00:00Z`))
  return options.map(o => ({ ...o, label: o.label.replace('{weekday}', day) }))
}

/** Shown before saving when an answer would change a saved preference (the newest wins). */
function ChangeWarning({ item, answer }: { item: CheckInItem; answer?: string }) {
  const replaces = answer === 'weekday' || answer === 'daily' ? item.timing?.conflicts[answer] : null
  if (!replaces) return null
  return <p className="warning small">This changes your saved “{lowerFirst(replaces)}”.</p>
}

/** "Saved for future plans: …" under a suggestion. */
function Saved({ result }: { result: Reflection }) {
  const saved = result.saved_preferences ?? []
  if (!saved.length) return null
  return <p className="fb-saved-note small" role="status">
    Saved for future plans: {saved.map(p => lowerFirst(p.label)).join(', ')}.
    {' '}You can change this in your profile.
  </p>
}

/** "Noted: …" for preferences learned from what worked. */
function Learned({ learned }: { learned: SavedPreference[] }) {
  if (!learned.length) return null
  return <p className="fb-saved-note small" role="status">
    Noted from what worked: {learned.map(p => lowerFirst(p.label)).join(', ')}.
    {' '}You can change this in your profile.
  </p>
}

function SuggestionCard({ result, session, decision, onDecide }: {
  result: Reflection; session: Session; decision?: Decision; onDecide: (decision: Decision) => void
}) {
  const s = result.suggestion
  if (!s) return <div className="fb-suggestion"><p>{result.message}</p><Saved result={result} /></div>
  const when = s.start
    ? itemWhen({ id: result.item_id, ...s, repeat: 'once' } as unknown as PlanItem, session.today, session.timezone)
    : null
  return <div className="fb-suggestion" aria-label={`Suggestion: ${s.title}`}>
    <h3>{s.title}</h3>
    {when && <p className="small">{when.day}, {when.time}</p>}
    <p className="fb-if-then">{s.if_then}</p>
    {s.backup && <p className="small">Backup plan: {s.backup}</p>}
    {FIT_NOTE[s.fit] && <p className="muted small">{FIT_NOTE[s.fit]}</p>}
    <Saved result={result} />
    {decision
      ? <p className="small" role="status">{decision === 'kept' ? 'Noted: you’ll try this.' : 'Skipped.'}</p>
      : <div className="rx-start">
        <button type="button" className="rx-primary" onClick={() => onDecide('kept')}>I’ll try this</button>
        <button type="button" className="rx-chip" onClick={() => onDecide('dismissed')}>Not for me</button>
      </div>}
  </div>
}
