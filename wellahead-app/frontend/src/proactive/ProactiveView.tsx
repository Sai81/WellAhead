import { useEffect, useRef } from 'react'
import type { Session } from '../api'
import { CheckIns } from '../feedback/CheckInCard'
import '../feedback/feedback.css'
import { useScheduleLoop } from '../feedback/useScheduleLoop'
import { PlanCard } from '../reactive/PlanCard'
import '../reactive/reactive.css'
import { N_MAX, N_MIN, planPhase, type NoticeKind } from './proactiveState'
import { AnticipationsCard } from './AnticipationsCard'
import { LoadCard } from './LoadCard'
import { useProactiveFlow } from './useProactiveFlow'

const NOTICE_TITLES: Record<NoticeKind, string> = {
  steady: 'Your week ahead looks manageable',
  calendar_unavailable: 'Your calendar couldn’t be read',
  insufficient_baselines: 'Not enough history yet to look ahead',
  dismissed: 'Nothing to plan around',
  safety: 'Let’s pause the routine plan',
  error: 'Something went wrong',
}

// The notice styles live in reactive.css. These map onto the three that exist, so the proactive
// screen needs no new CSS.
const NOTICE_STYLES: Record<NoticeKind, string> = {
  steady: 'rx-no_change',
  calendar_unavailable: 'rx-error',
  insufficient_baselines: 'rx-no_change',
  dismissed: 'rx-no_change',
  safety: 'rx-safety',
  error: 'rx-error',
}

const LOADING = {
  looking: 'Reading your calendar for the days ahead…',
  planning: 'Looking for room to fit something in…',
}

export function ProactiveView({ session, referenceDays = 14 }: { session: Session; referenceDays?: 7 | 14 }) {
  const flow = useProactiveFlow(session, referenceDays)
  const { state } = flow
  const loop = useScheduleLoop({
    journey: 'proactive', session, sessionId: state.sessionId,
    items: state.plan?.items ?? [], status: state.plan?.status ?? {},
    onReplace: flow.replaceItems, onStartPlan: flow.startPlan, onSafety: flow.safety, onProblem: flow.problem,
  })
  const busy = ['looking', 'planning', 'starting'].includes(state.phase)
  const loading = state.phase === 'looking' || state.phase === 'planning' ? LOADING[state.phase] : null
  const end = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (state.timeline.length) end.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [state.timeline.length])

  return <div className="rx-layout">
    <aside className="rx-side">
      <section className="panel rx-settings" aria-labelledby="px-lookahead">
        <h2 id="px-lookahead">Look ahead</h2>
        <p className="muted small">Reads how booked your next few days are, says which of your routines could slip, and asks what you think before suggesting anything.</p>
        {session.assistant.mode === 'model' && <p className="rx-model-note small" role="note">
          The reasoning and suggestions are written with an AI model ({session.assistant.model} by {session.assistant.provider}).
          Looking ahead sends it Your usual and goals, the times your calendar shows you as busy, and your saved timing preferences for each activity.
          Your name, email and calendar event details are not included. If the model is unavailable, WellAhead uses its built-in rules instead.
        </p>}
        <label>Look ahead over
          <span className="rx-days">
            <input type="number" min={N_MIN} max={N_MAX} value={state.settings.n_days} disabled={busy}
              onChange={event => flow.setSettings({ n_days: Number(event.target.value) })} />
            <span className="muted small">days ({N_MIN}–{N_MAX})</span>
          </span>
        </label>
        <button type="button" className="rx-primary" disabled={busy} onClick={flow.run}>
          {state.phase === 'idle' ? 'Look ahead' : 'Look again'}
        </button>
      </section>

      {session.mode === 'demo' && <details className="panel rx-testing">
        <summary>Testing options</summary>
        <label className="rx-check">
          <input type="checkbox" checked={state.settings.collect_feedback} disabled={busy}
            onChange={event => flow.setSettings({ collect_feedback: event.target.checked })} />
          Ask what I think first
        </label>
        <p className="muted small">Untick for the no-feedback baseline in the 40-scenario comparison.</p>
        <label>Health data
          <select value={state.settings.health_scenario} disabled={busy}
            onChange={event => flow.setSettings({ health_scenario: event.target.value as 'routine' | 'sparse' })}>
            <option value="routine">Routine (baselines known)</option>
            <option value="sparse">Sparse history</option>
          </select>
        </label>
        <label>Calendar
          <select value={state.settings.calendar_scenario} disabled={busy}
            onChange={event => flow.setSettings({ calendar_scenario: event.target.value as 'week_ahead' | 'busy' | 'empty' | 'denied' })}>
            <option value="week_ahead">A loaded week ahead</option>
            <option value="busy">Busy days</option>
            <option value="empty">Empty</option>
            <option value="denied">Permission denied</option>
          </select>
        </label>
      </details>}
    </aside>

    <section className="rx-timeline" aria-label="Look ahead steps">
      {state.phase === 'idle' && <p className="empty">Choose how many days to look ahead over, then select Look ahead.</p>}

      {state.timeline.map(step => {
        switch (step.kind) {
          case 'load':
            return <LoadCard key={step.id} window={step.window} load={step.load}
              signals={step.signals} calendar={step.calendar} timezone={session.timezone} />
          case 'anticipations':
            return <AnticipationsCard key={step.id} anticipations={step.anticipations} options={step.options}
              feedback={state.feedback} today={session.today} editable={state.phase === 'awaiting_feedback'}
              canSubmit={flow.canSubmit} onPick={flow.pick} onFreeText={flow.setFreeText}
              onSubmit={flow.submitFeedback} />
          case 'user_feedback':
            return <p key={step.id} className="rx-bubble"><span className="visually-hidden">Your view: </span>{step.text}</p>
          case 'plan':
            return state.plan && <PlanCard key={step.id} items={state.plan.items} status={state.plan.status}
              phase={planPhase(state.phase)} started={state.started} session={session} loop={loop}
              onAccept={flow.accept} onReject={flow.reject}
              heading="Your plan for the days ahead" step={3} startLabel="Start this plan" />
          case 'notice':
            return <article key={step.id} className={`panel rx-notice ${NOTICE_STYLES[step.notice]}`}
              role={step.notice === 'error' || step.notice === 'calendar_unavailable' ? 'alert' : undefined}>
              <h2>{NOTICE_TITLES[step.notice]}</h2>
              <p>{step.message}</p>
            </article>
        }
      })}

      {loading && <p className="empty rx-loading" role="status"><span className="rx-spinner" aria-hidden="true" />{loading}</p>}
      <div ref={end} />
      {/* The previous plan's check-in sits below this run; the plan started in this run waits for the next one. */}
      <CheckIns session={session} refreshKey={state.phase} journey="proactive" exclude={state.sessionId} />
    </section>
  </div>
}
