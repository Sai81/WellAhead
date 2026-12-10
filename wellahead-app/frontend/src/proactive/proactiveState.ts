import type { ItemStatus, Phase } from '../reactive/reactiveState'
import type { GroupedCalendar, PlanItem, StartResponse } from '../reactive/types'
import type {
  Anticipation,
  Baseline,
  DayLoad,
  Feedback,
  FeedbackOption,
  FeedbackResponse,
  LookAheadRequest,
  LookAheadResponse,
  Signals,
} from './types'

/**
 * Where the look ahead is. The phase names are the reactive journey's, so the two screens share
 * `ItemStatus`, the plan card and the busy/idle rules.
 *
 * 'looking' replaces 'diagnosing' and 'awaiting_feedback' replaces 'awaiting_answers'.
 */
export type ProactivePhase =
  | 'idle'
  | 'looking' // backend reads the forward calendar and asks the agent what could slip
  | 'awaiting_feedback'
  | 'planning' // backend asks the agent for a mitigation plan
  | 'reviewing'
  | 'starting'
  | 'started'
  | 'ended' // nothing to plan: steady week, no calendar, no baseline, dismissed, safety or error

export type NoticeKind =
  | 'steady'
  | 'calendar_unavailable'
  | 'insufficient_baselines'
  | 'dismissed'
  | 'safety'
  | 'error'

export type Step =
  | { kind: 'load'; id: string; window: { start_date: string; end_date: string }; load: DayLoad[]; signals: Signals; baselines: Baseline[]; calendar: GroupedCalendar }
  | { kind: 'anticipations'; id: string; anticipations: Anticipation[]; options: FeedbackOption[] }
  | { kind: 'user_feedback'; id: string; text: string }
  | { kind: 'plan'; id: string }
  | { kind: 'notice'; id: string; notice: NoticeKind; message: string }

export type ProactiveState = {
  phase: ProactivePhase
  settings: LookAheadRequest
  sessionId: string | null
  timeline: Step[]
  feedback: Record<string, Feedback>
  plan: { items: PlanItem[]; status: Record<string, ItemStatus>; problems: Record<string, string>; dropped: number } | null
  started: StartResponse | null
}

export const N_MIN = 3
export const N_MAX = 14

export const initialState: ProactiveState = {
  phase: 'idle',
  settings: { n_days: 7, collect_feedback: true, health_scenario: 'routine', calendar_scenario: 'week_ahead' },
  sessionId: null,
  timeline: [],
  feedback: {},
  plan: null,
  started: null,
}

export type Action =
  | { type: 'settings'; settings: Partial<LookAheadRequest> }
  | { type: 'look_start' }
  | { type: 'look_done'; res: LookAheadResponse }
  | { type: 'pick'; anticipationId: string; optionId: string }
  | { type: 'free_text'; anticipationId: string; text: string }
  | { type: 'feedback_start'; summary: string }
  | { type: 'feedback_done'; res: FeedbackResponse }
  | { type: 'item'; itemId: string; status: ItemStatus; problem?: string }
  | { type: 'item_revised'; item: PlanItem }
  // From the schedule feedback loop (feedback/useScheduleLoop.ts).
  | { type: 'replace_items'; items: PlanItem[]; status: ItemStatus }
  | { type: 'safety'; message: string }
  | { type: 'problem'; message: string }
  | { type: 'start' }
  | { type: 'started'; res: StartResponse }
  | { type: 'failed'; message: string; backTo: ProactivePhase }

let counter = 0
const uid = (prefix: string) => `${prefix}-${++counter}`

function notice(kind: NoticeKind, message: string): Step {
  return { kind: 'notice', id: uid('notice'), notice: kind, message }
}

function withPlan(state: ProactiveState, items: PlanItem[], dropped: number): ProactiveState {
  return {
    ...state,
    phase: 'reviewing',
    plan: { items, dropped, problems: {}, status: Object.fromEntries(items.map(i => [i.id, 'pending' as ItemStatus])) },
    timeline: [...state.timeline, { kind: 'plan', id: uid('plan') }],
  }
}

export function reducer(state: ProactiveState, action: Action): ProactiveState {
  switch (action.type) {
    case 'settings': {
      const settings = { ...state.settings, ...action.settings }
      settings.n_days = Math.min(N_MAX, Math.max(N_MIN, Math.round(settings.n_days) || 7))
      return { ...state, settings }
    }
    case 'look_start':
      return { ...initialState, settings: state.settings, phase: 'looking' }

    case 'look_done': {
      const res = action.res
      if (res.status === 'insufficient_baselines') {
        return { ...state, phase: 'ended', timeline: [notice(res.status, res.message)] }
      }
      const load: Step = {
        kind: 'load', id: uid('load'), window: res.window,
        load: 'day_load' in res ? res.day_load : [],
        signals: 'signals' in res ? res.signals : {
          heavy_days: [], late_days: [], early_days: [], squeezed_days: [],
          average_busy_minutes: null, busier_than_average_days: [],
        },
        baselines: res.baselines,
        calendar: res.upcoming_calendar,
      }
      if (res.status === 'calendar_unavailable' || res.status === 'steady') {
        return { ...state, phase: 'ended', timeline: [load, notice(res.status, res.message)] }
      }
      const base: ProactiveState = { ...state, sessionId: res.session_id, timeline: [load] }
      if (res.status === 'plan') return withPlan(base, res.plan.items, res.plan.dropped)
      return {
        ...base,
        phase: 'awaiting_feedback',
        timeline: [...base.timeline, {
          kind: 'anticipations', id: uid('ant'),
          anticipations: res.anticipations, options: res.feedback_options,
        }],
      }
    }

    case 'pick':
      if (state.phase !== 'awaiting_feedback') return state
      return {
        ...state,
        feedback: {
          ...state.feedback,
          [action.anticipationId]: {
            ...state.feedback[action.anticipationId],
            anticipation_id: action.anticipationId,
            option_id: action.optionId,
          },
        },
      }
    case 'free_text': {
      const previous = state.feedback[action.anticipationId]
      if (state.phase !== 'awaiting_feedback' || !previous) return state
      return { ...state, feedback: { ...state.feedback, [action.anticipationId]: { ...previous, free_text: action.text } } }
    }
    case 'feedback_start':
      return { ...state, phase: 'planning', timeline: [...state.timeline, { kind: 'user_feedback', id: uid('fb'), text: action.summary }] }
    case 'feedback_done':
      if (action.res.status === 'safety' || action.res.status === 'dismissed') {
        return { ...state, phase: 'ended', timeline: [...state.timeline, notice(action.res.status, action.res.message)] }
      }
      return withPlan(state, action.res.plan.items, action.res.plan.dropped)

    case 'item': {
      if (!state.plan) return state
      const problems = { ...state.plan.problems }
      if (action.problem) problems[action.itemId] = action.problem
      else delete problems[action.itemId]
      return { ...state, plan: { ...state.plan, problems, status: { ...state.plan.status, [action.itemId]: action.status } } }
    }
    case 'item_revised': {
      if (!state.plan) return state
      return {
        ...state,
        plan: {
          ...state.plan,
          items: state.plan.items.map(i => (i.id === action.item.id ? action.item : i)),
          status: { ...state.plan.status, [action.item.id]: 'revised' },
        },
      }
    }
    case 'replace_items': {
      if (!state.plan) return state
      const byOld = new Map(action.items.map(item => [item.replaces ?? item.id, item]))
      const items = state.plan.items.map(item => byOld.get(item.id) ?? item)
      const fresh = new Set(action.items.map(item => item.id))
      return {
        ...state,
        plan: {
          ...state.plan, items, problems: {},
          status: Object.fromEntries(items.map(i => [i.id, fresh.has(i.id) ? action.status : state.plan!.status[i.id] ?? 'pending'])),
        },
      }
    }
    case 'safety':
      return { ...state, phase: 'ended', timeline: [...state.timeline, notice('safety', action.message)] }
    case 'problem':
      return { ...state, timeline: [...state.timeline, notice('error', action.message)] }
    case 'start':
      return { ...state, phase: 'starting' }
    case 'started':
      return { ...state, phase: 'started', started: action.res }
    case 'failed': {
      // If starting failed (e.g. the calendar changed), let the student review timed items again.
      const plan = state.plan && action.backTo === 'reviewing'
        ? {
            ...state.plan,
            status: Object.fromEntries(state.plan.items.map(i => [i.id, i.start ? 'pending' as ItemStatus : state.plan!.status[i.id]])),
          }
        : state.plan
      return { ...state, plan, phase: action.backTo, timeline: [...state.timeline, notice('error', action.message)] }
    }
  }
}

export function canSubmit(state: ProactiveState): boolean {
  const step = state.timeline.find(s => s.kind === 'anticipations')
  if (state.phase !== 'awaiting_feedback' || step?.kind !== 'anticipations') return false
  return step.anticipations.every(item => {
    const given = state.feedback[item.id]
    if (!given?.option_id) return false
    return given.option_id !== 'other' || Boolean(given.free_text?.trim())
  })
}

/** Items not yet marked Looks good or Doesn't fit. */
export function undecided(state: ProactiveState): number {
  if (!state.plan) return 0
  return Object.values(state.plan.status).filter(s => s === 'pending').length
}

/** The reactive plan card expects its own phase names; only these three overlap. */
export function planPhase(phase: ProactivePhase): Phase {
  if (phase === 'reviewing' || phase === 'starting' || phase === 'started') return phase
  return 'ended'
}
