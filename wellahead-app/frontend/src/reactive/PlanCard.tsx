import { itemWhen } from './format'
import type { ItemStatus, Phase } from './reactiveState'
import type { PlanItem, StartResponse } from './types'

const REASONS = [
  { id: 'commute', label: 'That’s my commute' },
  { id: 'too_tired', label: 'Too tired then' },
  { id: 'other_plans', label: 'I have other plans' },
]

export function PlanCard({ items, status, problems, phase, undecided, started, demo, today, timezone, onAccept, onReject, onReason, onStart, heading = 'Your 3-day plan', step = 4, startLabel = 'Start 3-day plan' }: {
  items: PlanItem[]
  status: Record<string, ItemStatus>
  problems: Record<string, string>
  phase: Phase
  undecided: number
  started: StartResponse | null
  demo: boolean
  today: string
  timezone: string
  onAccept: (id: string) => void
  onReject: (id: string) => void
  onReason: (id: string, reason: string) => void
  onStart: () => void
  // The proactive screen reuses this card with its own wording. The defaults keep the reactive
  // check-in exactly as it was.
  heading?: string
  step?: number
  startLabel?: string
}) {
  const followUp = started && new Intl.DateTimeFormat(undefined, {
    timeZone: timezone, weekday: 'long', hour: 'numeric', minute: '2-digit',
  }).format(new Date(started.follow_up_at))
  const added = started?.calendar_events_added
  const timed = items.some(item => item.start)

  return <article className="panel rx-card rx-plan" aria-labelledby="rx-plan">
    <div className="section-heading">
      <h2 id="rx-plan"><span className="rx-step">{step}</span> {heading}</h2>
      <p className="muted small">Checked against your calendar</p>
    </div>
    <ul className="rx-items">
      {items.map(item => {
        const state = status[item.id] ?? 'pending'
        const when = itemWhen(item, today, timezone)
        return <li key={item.id} className={`rx-item rx-${state}`} aria-label={item.title}>
          <div className="rx-item-row">
            <div className="rx-when"><strong>{when.day}</strong><span>{when.time}</span></div>
            <div className="rx-what">
              <h3>{item.title}</h3>
              <p className="muted small">{item.rationale}</p>
              {item.needs_calendar_check && <p className="warning small">Calendar unavailable: check this time yourself.</p>}
            </div>
            <div className="rx-item-actions">
              {phase === 'reviewing' && state === 'pending' && <>
                <button type="button" className="secondary" onClick={() => onAccept(item.id)}>Looks good</button>
                <button type="button" className="plain" onClick={() => onReject(item.id)}>Doesn’t fit</button>
              </>}
              {state === 'accepted' && <span className="rx-ok">Accepted ✓</span>}
              {state === 'revised' && <span className="rx-ok">Revised ✓</span>}
              {state === 'revising' && <span className="muted small" role="status">Finding another option…</span>}
            </div>
          </div>
          {state === 'asking' && <div className="rx-reasons" role="group" aria-label={`Why ${item.title} doesn’t fit`}>
            <span className="muted small">What’s wrong with this?</span>
            {REASONS.map(reason => <button key={reason.id} type="button" className="rx-chip rx-small"
              onClick={() => onReason(item.id, reason.id)}>{reason.label}</button>)}
            {problems[item.id] && <p className="warning small" role="alert">{problems[item.id]}</p>}
          </div>}
        </li>
      })}
    </ul>
    {(phase === 'reviewing' || phase === 'starting') && <div className="rx-start">
      <button type="button" className="rx-primary" disabled={undecided > 0 || phase === 'starting'} onClick={onStart}>
        {phase === 'starting' ? 'Starting…' : startLabel}
      </button>
      {undecided > 0 && <span className="muted small">Review each item first ({undecided} left).</span>}
      {demo && timed && <span className="muted small">Starting adds timed items to your demo calendar.</span>}
    </div>}
    {phase === 'started' && <p className="rx-started" role="status">
      Plan started. {added === undefined
        ? 'Google Calendar access is read-only. '
        : added > 0
          ? `Added ${added} ${added === 1 ? 'event' : 'events'} to your demo calendar. `
          : 'Your suggestions are flexible and stay in this plan. '}
      Follow-up {followUp ?? 'in a few days'}.
    </p>}
  </article>
}
