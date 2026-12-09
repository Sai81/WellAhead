import { useState } from 'react'
import { write, type Session } from '../api'
import type { Answer, DetectedPreference, ScheduleQuestion, Source } from '../reactive/types'

const COMPONENT_HINT: Record<string, string> = {
  capability: 'energy or remembering', opportunity: 'time, place or travel', motivation: 'how you feel about it',
}

/**
 * One round of the schedule feedback loop: COM-B questions about why times don't fit, then
 * a note that new times are in the plan above (and an offer to remember any typed preference).
 */
export function ScheduleRoundCard({ round, questions, source, result, answers, editable, canSend, session, onPick, onFreeText, onSend }: {
  round: number
  questions: ScheduleQuestion[]
  source: Source
  result?: { updated: number; source: Source; preferences: DetectedPreference[] }
  answers: Record<string, Answer>
  editable: boolean
  canSend: boolean
  session: Session
  onPick: (questionId: string, optionId: string) => void
  onFreeText: (questionId: string, text: string) => void
  onSend: () => void
}) {
  return <article className="panel rx-card" aria-labelledby={`rx-round-${round}`}>
    <div className="section-heading">
      <h2 id={`rx-round-${round}`}>{questions.filter(q => q.kind === 'why').length === 1
        ? 'Why doesn’t this time work?' : 'Why don’t these times work?'}</h2>
      <p className="muted small">{round > 1 ? `Round ${round} · ` : ''}{source === 'model' ? 'Questions written with AI' : 'Quick questions'}</p>
    </div>
    <p className="muted small fb-round-intro">
      Times often don’t work for a reason we can plan around: energy, time and place, or how you feel about it.
    </p>
    {questions.map(question => {
      const answer = answers[question.id]
      const picked = question.options.find(o => o.id === answer?.option_id)
      return <fieldset key={question.id} className="rx-question" disabled={!editable}>
        <legend>{question.text}</legend>
        <div className="rx-chips">
          {question.options.map(option => {
            const on = answer?.option_id === option.id
            return <button key={option.id} type="button" className={on ? 'rx-chip rx-on' : 'rx-chip'}
              aria-pressed={on} onClick={() => onPick(question.id, option.id)}>{option.label}</button>
          })}
        </div>
        {question.kind === 'why' && picked && COMPONENT_HINT[picked.com_b] &&
          <p className="fb-tag">Barrier type: {picked.com_b} ({COMPONENT_HINT[picked.com_b]})</p>}
        {question.allow_free_text && question.kind === 'why' && answer?.option_id === 'other' &&
          <label className="rx-free">What gets in the way?
            <input value={answer.free_text ?? ''} maxLength={280} placeholder="e.g. I don’t like walking in the afternoon"
              onChange={event => onFreeText(question.id, event.target.value)} />
          </label>}
      </fieldset>
    })}
    {editable && <button type="button" className="rx-primary" disabled={!canSend} onClick={onSend}>Find new times</button>}
    {result && <RoundResult result={result} session={session} />}
  </article>
}

function RoundResult({ result, session }: {
  result: { updated: number; source: Source; preferences: DetectedPreference[] }; session: Session
}) {
  const [saved, setSaved] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function remember() {
    setProblem(null)
    try {
      for (const p of result.preferences) {
        await write('/feedback/preferences', 'POST', session, { window: p.window, stance: p.stance })
      }
      window.dispatchEvent(new Event('wellahead:timing-preferences'))
      setSaved(true)
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not save that preference.')
    }
  }

  return <div className="fb-round-result" role="status">
    <p>
      {result.updated === 1 ? 'A new time is' : `${result.updated} new times are`} in your plan above.
      Mark {result.updated === 1 ? 'it' : 'each'} <strong>Looks good</strong> or <strong>Doesn’t fit</strong>, then Continue.
      {' '}<button type="button" className="plain small"
        onClick={() => document.getElementById('rx-plan-card')?.scrollIntoView({ behavior: 'smooth' })}>Show plan</button>
    </p>
    {result.preferences.length > 0 && !saved && <div className="fb-other">
      <span className="muted small">Remember this for future plans?</span>
      <span className="fb-pref-list">{result.preferences.map(p => <span key={p.window} className="fb-pref">{p.label}</span>)}</span>
      <button type="button" className="rx-chip rx-small" onClick={remember}>Save preference</button>
    </div>}
    {saved && <p className="small">Saved. New plans will follow it.</p>}
    {problem && <p className="warning small" role="alert">{problem}</p>}
  </div>
}
