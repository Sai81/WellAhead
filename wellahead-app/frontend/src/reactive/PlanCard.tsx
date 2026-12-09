import { itemWhen } from './format'
import type { ItemStatus, Phase } from './reactiveState'
import type { PlanItem } from './types'

const COM_B_LABEL = { capability: 'capability', opportunity: 'opportunity', motivation: 'motivation' }

/**
 * The plan review: each item is marked feasible ("Looks good") or not ("Doesn't fit"), then
 * Continue. Anything not feasible goes to the schedule feedback loop; all feasible starts the plan.
 */
export function PlanCard({ items, status, phase, undecided, infeasible, followUpAt, today, timezone, onAccept, onReject, onContinue }: {
  items: PlanItem[]
  status: Record<string, ItemStatus>
  phase: Phase
  undecided: number
  infeasible: number
  followUpAt: string | null
  today: string
  timezone: string
  onAccept: (id: string) => void
  onReject: (id: string) => void
  onContinue: () => void
}) {
  const followUp = followUpAt && new Intl.DateTimeFormat(undefined, {
    timeZone: timezone, weekday: 'long', hour: 'numeric', minute: '2-digit',
  }).format(new Date(followUpAt))
  const reviewing = phase === 'reviewing'
  const working = phase === 'starting' || phase === 'round_asking'

  return <article className="panel rx-card rx-plan" aria-labelledby="rx-plan" id="rx-plan-card">
    <div className="section-heading">
      <h2 id="rx-plan"><span className="rx-step">4</span> Your 3-day plan</h2>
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
              <h3>{item.title}{item.replaces && <span className="rx-new"> New time</span>}</h3>
              <p className="muted small">{item.rationale}</p>
              {item.com_b && <p className="rx-comb small">Barrier addressed: {COM_B_LABEL[item.com_b]}</p>}
              {item.needs_calendar_check && <p className="warning small">Calendar unavailable: check this time yourself.</p>}
            </div>
            <div className="rx-item-actions" role="group" aria-label={`Does ${item.title} work for you?`}>
              {reviewing && <>
                <button type="button" className={state === 'accepted' ? 'secondary rx-on' : 'secondary'}
                  aria-pressed={state === 'accepted'} onClick={() => onAccept(item.id)}>Looks good</button>
                <button type="button" className={state === 'infeasible' ? 'plain rx-off' : 'plain'}
                  aria-pressed={state === 'infeasible'} onClick={() => onReject(item.id)}>Doesn’t fit</button>
              </>}
              {!reviewing && state === 'accepted' && <span className="rx-ok">Works ✓</span>}
              {!reviewing && state === 'infeasible' && <span className="muted small">Doesn’t fit</span>}
            </div>
          </div>
        </li>
      })}
    </ul>
    {(reviewing || working) && <div className="rx-start">
      <button type="button" className="rx-primary" disabled={undecided > 0 || working} onClick={onContinue}>
        {phase === 'starting' ? 'Starting…' : phase === 'round_asking' ? 'One moment…' : 'Continue'}
      </button>
      <span className="muted small">
        {undecided > 0 ? `Mark each item first (${undecided} left).`
          : infeasible > 0 ? `Next: a quick question about ${infeasible === 1 ? 'the time that doesn’t fit' : `the ${infeasible} times that don’t fit`}.`
          : 'Everything works, so Continue starts your 3-day plan.'}
      </span>
    </div>}
    {phase === 'started' && <p className="rx-started" role="status">
      Plan started. I’ll check in {followUp ?? 'in a few days'} to ask how it went. Nothing is added to your Google Calendar.
    </p>}
  </article>
}
