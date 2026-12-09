import { formatDate } from '../api'
import { dayLabel } from '../reactive/format'
import type { Anticipation, Feedback, FeedbackOption } from './types'

const LABELS = { steps: 'Daily steps', sleep: 'Main sleep' }

function days(item: Anticipation, today: string): string {
  const names = item.dates.map(date => dayLabel(date, today))
  if (names.length === 1) return `${names[0]}, ${formatDate(item.dates[0])}`
  return names.join(' and ')
}

/**
 * What could slip over the window, and the student's view of each one. The choices are the same
 * every time — they ask whether the anticipation is right — so the backend fixes them rather than
 * letting the agent write them.
 */
export function AnticipationsCard({ anticipations, options, feedback, today, editable, canSubmit, onPick, onFreeText, onSubmit }: {
  anticipations: Anticipation[]
  options: FeedbackOption[]
  feedback: Record<string, Feedback>
  today: string
  editable: boolean
  canSubmit: boolean
  onPick: (anticipationId: string, optionId: string) => void
  onFreeText: (anticipationId: string, text: string) => void
  onSubmit: () => void
}) {
  return <article className="panel rx-card" aria-labelledby="px-ant">
    <div className="section-heading">
      <h2 id="px-ant"><span className="rx-step">2</span> What could slip</h2>
      <p className="muted small">Based on how booked those days are — tell WellAhead if it has this wrong</p>
    </div>
    {anticipations.map(item => {
      const given = feedback[item.id]
      return <fieldset key={item.id} className="rx-question" disabled={!editable}>
        <legend>{LABELS[item.metric]} · {days(item, today)}</legend>
        <p className="rx-why small">{item.reasoning}</p>
        <div className="rx-chips">
          {options.map(option => {
            const on = given?.option_id === option.id
            return <button key={option.id} type="button" className={on ? 'rx-chip rx-on' : 'rx-chip'}
              aria-pressed={on} onClick={() => onPick(item.id, option.id)}>{option.label}</button>
          })}
        </div>
        {given?.option_id === 'other' &&
          <label className="rx-free">Tell us a little more
            <input value={given.free_text ?? ''} maxLength={280} placeholder="A few words is enough"
              onChange={event => onFreeText(item.id, event.target.value)} />
          </label>}
      </fieldset>
    })}
    {editable && <button type="button" className="rx-primary" disabled={!canSubmit} onClick={onSubmit}>
      Send my view
    </button>}
  </article>
}
