import { useState } from 'react'
import type { Answer, Question } from './types'

/** Written out, since the check-in asks one question per flagged routine. */
const COUNTS: Record<number, string> = { 2: 'Two', 3: 'Three', 4: 'Four' }

export function QuestionsCard({ questions, answers, editable, canSubmit, onPick, onFreeText, onSubmit }: {
  questions: Question[]
  answers: Record<string, Answer>
  editable: boolean
  canSubmit: boolean
  onPick: (questionId: string, optionId: string) => void
  onFreeText: (questionId: string, text: string) => void
  onSubmit: () => void
}) {
  const [showWhy, setShowWhy] = useState(false)
  return <article className="panel rx-card" aria-labelledby="rx-questions">
    <div className="section-heading">
      <h2 id="rx-questions"><span className="rx-step">3</span> {questions.length === 1 ? 'A quick question' : `${COUNTS[questions.length] ?? questions.length} quick questions`}</h2>
      <button type="button" className="plain small" aria-expanded={showWhy} onClick={() => setShowWhy(!showWhy)}>
        Why am I being asked this?
      </button>
    </div>
    {questions.map(question => {
      const answer = answers[question.id]
      return <fieldset key={question.id} className="rx-question" disabled={!editable}>
        <legend>{question.text}</legend>
        {showWhy && question.why && <p className="rx-why small">{question.why}</p>}
        <div className="rx-chips">
          {question.options.map(option => {
            const on = answer?.option_id === option.id
            return <button key={option.id} type="button" className={on ? 'rx-chip rx-on' : 'rx-chip'}
              aria-pressed={on} onClick={() => onPick(question.id, option.id)}>{option.label}</button>
          })}
        </div>
        {question.allow_free_text && answer?.option_id === 'other' &&
          <label className="rx-free">Tell us a little more
            <input value={answer.free_text ?? ''} maxLength={280} placeholder="A few words is enough"
              onChange={event => onFreeText(question.id, event.target.value)} />
          </label>}
      </fieldset>
    })}
    {editable && <button type="button" className="rx-primary" disabled={!canSubmit} onClick={onSubmit}>Send answers</button>}
  </article>
}
