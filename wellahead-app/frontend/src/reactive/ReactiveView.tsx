import { useEffect, useRef } from 'react'
import type { Session } from '../api'
import { CalendarStrip } from './CalendarStrip'
import { ComparisonCard } from './ComparisonCard'
import { CheckIns } from '../feedback/CheckInCard'
import '../feedback/feedback.css'
import { useScheduleLoop } from '../feedback/useScheduleLoop'
import { PlanCard } from './PlanCard'
import { QuestionsCard } from './QuestionsCard'
import { N_MAX, N_MIN, type NoticeKind } from './reactiveState'
import { useReactiveFlow } from './useReactiveFlow'
import './reactive.css'

const NOTICE_TITLES: Record<NoticeKind, string> = {
  no_change: 'Your routine looks steady',
  insufficient_data: 'Not enough data to compare yet',
  safety: 'Let’s pause the routine plan',
  error: 'Something went wrong',
}

const LOADING = {
  diagnosing: 'Comparing your recent days with Your usual…',
  planning: 'Checking your calendar for the next 3 days…',
}

export function ReactiveView({ session, referenceDays = 14 }: { session: Session; referenceDays?: 7 | 14 }) {
  const flow = useReactiveFlow(session, referenceDays)
  const { state } = flow
  const loop = useScheduleLoop({
    journey: 'reactive', session, sessionId: state.sessionId,
    items: state.plan?.items ?? [], status: state.plan?.status ?? {},
    onReplace: flow.replaceItems, onStartPlan: flow.startPlan, onSafety: flow.safety, onProblem: flow.problem,
  })
  const busy = ['diagnosing', 'planning', 'starting'].includes(state.phase)
  const loading = state.phase === 'diagnosing' || state.phase === 'planning' ? LOADING[state.phase] : null
  const end = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (state.timeline.length) end.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [state.timeline.length])

  return <div className="rx-layout">
    <aside className="rx-side">
      <section className="panel rx-settings" aria-labelledby="rx-checkin">
        <h2 id="rx-checkin">Routine check-in</h2>
        <p className="muted small">Compares each of your recent routines with Your usual, then asks what changed before suggesting anything.</p>
        <p className="muted small rx-usual">Your usual: the average of {referenceDays} days, as on the <a href="#">dashboard</a>.</p>
        {session.assistant.mode === 'model' && <p className="rx-model-note small" role="note">
          Questions and suggestions are written with an AI model ({session.assistant.model} by {session.assistant.provider}).
          Running a check-in sends it your daily step and sleep totals, Your usual and goals, your average bedtime, wake time, Active Zone Minutes, resting heart rate, workouts and calories burnt against your usual, the times your calendar shows you as busy, your saved timing preferences for each activity, and your answers.
          Your name, email and calendar event details are not included. If the model is unavailable, WellAhead uses its built-in rules instead.
        </p>}
        <label>Look back over
          <span className="rx-days">
            <input type="number" min={N_MIN} max={N_MAX} value={state.settings.n_days} disabled={busy}
              onChange={event => flow.setSettings({ n_days: Number(event.target.value) })} />
            <span className="muted small">days ({N_MIN}–{N_MAX})</span>
          </span>
        </label>
        <button type="button" className="rx-primary" disabled={busy} onClick={flow.run}>
          {state.phase === 'idle' ? 'Run check-in' : 'Run again'}
        </button>
      </section>

      {session.mode === 'demo' && <details className="panel rx-testing">
        <summary>Testing options</summary>
        <label className="rx-check">
          <input type="checkbox" checked={state.settings.clarify} disabled={busy}
            onChange={event => flow.setSettings({ clarify: event.target.checked })} />
          Ask clarifying questions
        </label>
        <p className="muted small">Untick for the no-clarification baseline in the 40-scenario comparison.</p>
        <label>Health data
          <select value={state.settings.health_scenario} disabled={busy}
            onChange={event => flow.setSettings({ health_scenario: event.target.value as 'routine' | 'sparse' })}>
            <option value="routine">Routine (steps dropped)</option>
            <option value="sparse">Sparse history</option>
          </select>
        </label>
        <label>Calendar
          <select value={state.settings.calendar_scenario} disabled={busy}
            onChange={event => flow.setSettings({ calendar_scenario: event.target.value as 'busy' | 'empty' | 'denied' })}>
            <option value="busy">Busy days</option>
            <option value="empty">Empty</option>
            <option value="denied">Permission denied</option>
          </select>
        </label>
      </details>}
    </aside>

    <section className="rx-timeline" aria-label="Check-in steps">
      {state.phase === 'idle' && <p className="empty">Choose how many days to look back over, then select Run check-in.</p>}

      {state.timeline.map(step => {
        switch (step.kind) {
          case 'comparison':
            return <ComparisonCard key={step.id} window={step.window} comparisons={step.comparisons} context={step.context} />
          case 'calendar':
            return <CalendarStrip key={step.id} calendar={step.calendar} timeZone={session.timezone}
              comparisons={state.timeline.find(s => s.kind === 'comparison')?.comparisons ?? []} />
          case 'questions':
            return <QuestionsCard key={step.id} questions={step.questions} answers={state.answers}
              editable={state.phase === 'awaiting_answers'} canSubmit={flow.canSubmit}
              onPick={flow.pick} onFreeText={flow.setFreeText} onSubmit={flow.submitAnswers} />
          case 'user_answer':
            return <p key={step.id} className="rx-bubble"><span className="visually-hidden">Your answer: </span>{step.text}</p>
          case 'plan':
            return state.plan && <PlanCard key={step.id} items={state.plan.items} status={state.plan.status}
              phase={state.phase} started={state.started} session={session} loop={loop}
              onAccept={flow.accept} onReject={flow.reject} />
          case 'notice':
            return <article key={step.id} className={`panel rx-notice rx-${step.notice}`}
              role={step.notice === 'error' ? 'alert' : undefined}>
              <h2>{NOTICE_TITLES[step.notice]}</h2>
              <p>{step.message}</p>
            </article>
        }
      })}

      {loading && <p className="empty rx-loading" role="status"><span className="rx-spinner" aria-hidden="true" />{loading}</p>}
      <div ref={end} />
      {/* The previous plan's check-in sits below this run; the plan started in this run waits for the next one. */}
      <CheckIns session={session} refreshKey={state.phase} journey="reactive" exclude={state.sessionId} />
    </section>
  </div>
}
