import { useState } from 'react'
import { write, type Session } from '../api'
import { itemWhen } from './format'
import type { ScheduleLoop } from '../feedback/useScheduleLoop'
import type { ItemStatus, Phase } from './reactiveState'
import type { Answer, DetectedPreference, PlanItem, ScheduleQuestion } from './types'

// COM-B component a new time addresses, in plain words.
const ADDRESSES = {
  capability: 'Easier on your energy',
  opportunity: 'Fits your schedule',
  motivation: 'Easier to get started',
}

/**
 * The plan review and the schedule feedback loop, all in one card:
 * mark each item Looks good / Doesn't fit → Continue → for items that don't fit, short
 * questions open right under the item → Find new times → the new time replaces the item in
 * place → mark again. When everything looks good, Continue starts the plan.
 */
export function PlanCard({ items, status, phase: journeyPhase, followUpAt, session, loop, onAccept, onReject,
  heading = 'Your 3-day plan', step = 4, startLabel = 'Start 3-day plan' }: {
  items: PlanItem[]
  status: Record<string, ItemStatus>
  phase: Phase
  followUpAt: string | null
  session: Session
  loop: ScheduleLoop
  onAccept: (id: string) => void
  onReject: (id: string) => void
  // The proactive screen reuses this card with its own wording.
  heading?: string
  step?: number
  startLabel?: string
}) {
  const phase = loop.phaseFor(journeyPhase)
  const { round, answers, canSend, roundsDone, preferences, undecided, infeasible } = loop
  const onPick = loop.pick, onFreeText = loop.setText, onSend = loop.send
  const onContinue = loop.continueReview, onPreferencesDone = loop.clearPreferences
  const { today, timezone } = session
  const followUp = followUpAt && new Intl.DateTimeFormat(undefined, {
    timeZone: timezone, weekday: 'long', hour: 'numeric', minute: '2-digit',
  }).format(new Date(followUpAt))
  const reviewing = phase === 'reviewing'
  const answering = phase === 'round_answering' && round
  const busy = phase === 'starting' || phase === 'round_asking' || phase === 'round_working'

  return <article className="panel rx-card rx-plan" aria-labelledby="rx-plan">
    <div className="section-heading">
      <h2 id="rx-plan"><span className="rx-step">{step}</span> {heading}</h2>
      <p className="muted small">{answering ? 'Tell us what gets in the way' : 'Checked against your calendar'}</p>
    </div>
    <ul className="rx-items">
      {items.map(item => {
        const state = status[item.id] ?? 'pending'
        const when = itemWhen(item, today, timezone)
        const questions = answering ? round.questions.filter(q => q.item_id === item.id) : []
        return <li key={item.id} className={`rx-item rx-${state}${questions.length ? ' rx-asking-now' : ''}`} aria-label={item.title}>
          <div className="rx-item-row">
            <div className="rx-when"><strong>{when.day}</strong><span>{when.time}</span></div>
            <div className="rx-what">
              <h3>{item.title}{item.replaces && state === 'pending' && <span className="rx-new">New time</span>}</h3>
              <p className="muted small">{item.rationale}</p>
              {item.com_b && <p className="rx-addresses small">{ADDRESSES[item.com_b]}</p>}
              {item.needs_calendar_check && <p className="warning small">Calendar unavailable: check this time yourself.</p>}
            </div>
            <div className="rx-item-actions" role="group" aria-label={`Does ${item.title} work for you?`}>
              {reviewing && <>
                <button type="button" className={`rx-mark${state === 'accepted' ? ' rx-yes' : ''}`}
                  aria-pressed={state === 'accepted'} onClick={() => onAccept(item.id)}>Looks good</button>
                <button type="button" className={`rx-mark${state === 'infeasible' ? ' rx-no' : ''}`}
                  aria-pressed={state === 'infeasible'} onClick={() => onReject(item.id)}>Doesn’t fit</button>
              </>}
              {!reviewing && state === 'accepted' && <span className="rx-ok">Works ✓</span>}
              {!reviewing && state === 'infeasible' && !questions.length && <span className="muted small">Doesn’t fit</span>}
            </div>
          </div>
          {questions.length > 0 && <ItemQuestions questions={questions} answers={answers}
            onPick={onPick} onFreeText={onFreeText} />}
        </li>
      })}
    </ul>

    {preferences.length > 0 && reviewing && <SavePreferences preferences={preferences} session={session} onDone={onPreferencesDone} />}

    {(reviewing || busy || answering) && <div className="rx-start">
      {answering || phase === 'round_working'
        ? <button type="button" className="rx-primary" disabled={!canSend || phase === 'round_working'} onClick={onSend}>
            {phase === 'round_working' ? 'Finding new times…' : infeasible === 1 ? 'Find a new time' : 'Find new times'}
          </button>
        : <button type="button" className="rx-primary" disabled={undecided > 0 || busy} onClick={onContinue}>
            {phase === 'starting' ? 'Starting…' : phase === 'round_asking' ? 'One moment…'
              : infeasible > 0 ? 'Continue' : startLabel}
          </button>}
      <span className="muted small" role="status">{hint()}</span>
    </div>}
    {phase === 'started' && <p className="rx-started" role="status">
      Plan started. I’ll check in {followUp ?? 'in a few days'} to ask how it went. Nothing is added to your Google Calendar.
    </p>}
  </article>

  function hint() {
    if (phase === 'round_working') return 'Checking your calendar…'
    if (answering) return canSend ? '' : 'Answer the questions above.'
    if (undecided > 0) {
      return roundsDone > 0 ? 'Does the new time work? Mark it above.' : `Mark each item (${undecided} left).`
    }
    if (infeasible > 0) return 'Next: a quick question so we can find a better time.'
    return 'Everything works.'
  }
}

/** The questions for one item, one at a time: why it doesn't fit, then when would suit better. */
function ItemQuestions({ questions, answers, onPick, onFreeText }: {
  questions: ScheduleQuestion[]
  answers: Record<string, Answer>
  onPick: (questionId: string, optionId: string) => void
  onFreeText: (questionId: string, text: string) => void
}) {
  const ordered = [...questions].sort((a, b) => (a.kind === b.kind ? 0 : a.kind === 'why' ? -1 : 1))
  // Show the next question only once the one before it is answered.
  const shown = ordered.filter((_, index) => ordered.slice(0, index).every(q => answers[q.id]?.option_id))
  return <div className="rx-item-questions">
    {shown.map(question => {
      const answer = answers[question.id]
      return <fieldset key={question.id} className="rx-question">
        <legend>{question.text}</legend>
        <div className="rx-chips">
          {question.options.map(option => {
            const on = answer?.option_id === option.id
            return <button key={option.id} type="button" className={`rx-chip rx-small${on ? ' rx-on' : ''}`}
              aria-pressed={on} onClick={() => onPick(question.id, option.id)}>{option.label}</button>
          })}
        </div>
        {question.allow_free_text && question.kind === 'why' &&
          <input className="rx-free-inline" value={answer?.free_text ?? ''} maxLength={280}
            aria-label="Or say it in your own words" placeholder="Or say it in your own words, e.g. “I’m drained after lab”"
            onChange={event => {
              // Typing works on its own: with no button picked, it counts as "Something else".
              if (!answer?.option_id) onPick(question.id, 'other')
              onFreeText(question.id, event.target.value)
            }} />}
      </fieldset>
    })}
  </div>
}

function SavePreferences({ preferences, session, onDone }: {
  preferences: DetectedPreference[]; session: Session; onDone: () => void
}) {
  const [problem, setProblem] = useState<string | null>(null)
  async function save() {
    try {
      for (const p of preferences) {
        await write('/feedback/preferences', 'POST', session, { window: p.window, stance: p.stance })
      }
      window.dispatchEvent(new Event('wellahead:timing-preferences'))
      onDone()
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not save that preference.')
    }
  }
  return <div className="rx-remember" role="group" aria-label="Remember for future plans">
    <span>Remember <strong>{preferences.map(p => p.label.toLowerCase()).join(' and ')}</strong> for future plans?</span>
    <button type="button" className="rx-chip rx-small rx-on" onClick={save}>Save</button>
    <button type="button" className="rx-chip rx-small" onClick={onDone}>No thanks</button>
    {problem && <p className="warning small" role="alert">{problem}</p>}
  </div>
}
