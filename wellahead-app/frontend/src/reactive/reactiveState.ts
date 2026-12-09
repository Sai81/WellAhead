import type { AnswerResponse, Answer, Comparison, DetectedPreference, DiagnoseRequest, DiagnoseResponse, GroupedCalendar, PlanItem, Question, ScheduleAlternativesResponse, ScheduleQuestion, Source } from './types'

/** Where the check-in is. Only one phase accepts input at a time. */
export type Phase =
  | 'idle'
  | 'diagnosing' // backend compares data, reads past calendar, asks the agent
  | 'awaiting_answers'
  | 'planning' // backend reads upcoming calendar, asks the agent for a plan
  | 'reviewing'
  | 'round_asking' // items marked "Doesn't fit": backend asks the model why
  | 'round_answering'
  | 'round_working' // answers sent: backend asks the model for alternative times
  | 'starting'
  | 'started'
  | 'ended' // nothing to plan: no change, not enough data, safety, or an error

export type NoticeKind = 'no_change' | 'insufficient_data' | 'safety' | 'error'

/** Each timeline entry is a typed card, not a free-form chat message. */
export type Step =
  | { kind: 'comparison'; id: string; window: { start_date: string; end_date: string }; comparisons: Comparison[] }
  | { kind: 'calendar'; id: string; calendar: GroupedCalendar }
  | { kind: 'questions'; id: string; questions: Question[] }
  | { kind: 'user_answer'; id: string; text: string }
  | { kind: 'plan'; id: string }
  | { kind: 'notice'; id: string; notice: NoticeKind; message: string }
  | { kind: 'schedule_round'; id: string; roundId: string; round: number; questions: ScheduleQuestion[]; source: Source
      result?: { updated: number; source: Source; preferences: DetectedPreference[] } }

// pending -> accepted ("Looks good") or infeasible ("Doesn't fit"). Alternatives start pending again.
export type ItemStatus = 'pending' | 'accepted' | 'infeasible' | 'asking' | 'revising' | 'revised'

export type ReactiveState = {
  phase: Phase
  settings: DiagnoseRequest
  sessionId: string | null
  timeline: Step[]
  answers: Record<string, Answer>
  scheduleAnswers: Record<string, Answer>
  plan: { items: PlanItem[]; status: Record<string, ItemStatus>; problems: Record<string, string>; dropped: number } | null
  followUpAt: string | null
}

export const N_MIN = 3
export const N_MAX = 7

export const initialState: ReactiveState = {
  phase: 'idle',
  settings: { n_days: 7, clarify: true, health_scenario: 'routine', calendar_scenario: 'busy' },
  sessionId: null,
  timeline: [],
  answers: {},
  scheduleAnswers: {},
  plan: null,
  followUpAt: null,
}

export type Action =
  | { type: 'settings'; settings: Partial<DiagnoseRequest> }
  | { type: 'diagnose_start' }
  | { type: 'diagnose_done'; res: DiagnoseResponse }
  | { type: 'pick'; questionId: string; optionId: string }
  | { type: 'free_text'; questionId: string; text: string }
  | { type: 'answer_start'; summary: string }
  | { type: 'answer_done'; res: AnswerResponse }
  | { type: 'item'; itemId: string; status: ItemStatus; problem?: string }
  | { type: 'item_revised'; item: PlanItem }
  | { type: 'round_start' }
  | { type: 'round_questions'; roundId: string; round: number; questions: ScheduleQuestion[]; source: Source }
  | { type: 'round_limit'; items: PlanItem[] }
  | { type: 'schedule_pick'; questionId: string; optionId: string }
  | { type: 'schedule_free_text'; questionId: string; text: string }
  | { type: 'round_working' }
  | { type: 'round_done'; res: ScheduleAlternativesResponse }
  | { type: 'start' }
  | { type: 'started'; followUpAt: string }
  | { type: 'failed'; message: string; backTo: Phase }

let counter = 0
const uid = (prefix: string) => `${prefix}-${++counter}`

function notice(kind: NoticeKind, message: string): Step {
  return { kind: 'notice', id: uid('notice'), notice: kind, message }
}

function withPlan(state: ReactiveState, items: PlanItem[], dropped: number): ReactiveState {
  return {
    ...state,
    phase: 'reviewing',
    plan: { items, dropped, problems: {}, status: Object.fromEntries(items.map(i => [i.id, 'pending' as ItemStatus])) },
    timeline: [...state.timeline, { kind: 'plan', id: uid('plan') }],
  }
}

/** Swap each item an alternative `replaces` (or with the same id) for the new version. */
function replaceItems(state: ReactiveState, incoming: PlanItem[], status: ItemStatus): ReactiveState {
  if (!state.plan) return state
  const byOld = new Map(incoming.map(item => [item.replaces ?? item.id, item]))
  const items = state.plan.items.map(item => byOld.get(item.id) ?? item)
  const statuses = Object.fromEntries(items.map(item => [item.id,
    incoming.includes(item) ? status : state.plan!.status[item.id] ?? 'pending']))
  return { ...state, plan: { ...state.plan, items, status: statuses, problems: {} } }
}

export function reducer(state: ReactiveState, action: Action): ReactiveState {
  switch (action.type) {
    case 'settings': {
      const settings = { ...state.settings, ...action.settings }
      settings.n_days = Math.min(N_MAX, Math.max(N_MIN, Math.round(settings.n_days) || 7))
      return { ...state, settings }
    }
    case 'diagnose_start':
      return { ...initialState, settings: state.settings, phase: 'diagnosing' }

    case 'diagnose_done': {
      const res = action.res
      const comparison: Step = { kind: 'comparison', id: uid('cmp'), window: res.window, comparisons: res.comparisons }
      if (res.status === 'no_change' || res.status === 'insufficient_data') {
        return { ...state, phase: 'ended', timeline: [comparison, notice(res.status, res.message)] }
      }
      const base: ReactiveState = {
        ...state,
        sessionId: res.session_id,
        timeline: [comparison, { kind: 'calendar', id: uid('cal'), calendar: res.past_calendar }],
      }
      if (res.status === 'plan') return withPlan(base, res.plan.items, res.plan.dropped)
      return {
        ...base,
        phase: 'awaiting_answers',
        timeline: [...base.timeline, { kind: 'questions', id: uid('q'), questions: res.questions }],
      }
    }

    case 'pick':
      if (state.phase !== 'awaiting_answers') return state
      return {
        ...state,
        answers: { ...state.answers, [action.questionId]: { ...state.answers[action.questionId], question_id: action.questionId, option_id: action.optionId } },
      }
    case 'free_text': {
      const previous = state.answers[action.questionId]
      if (state.phase !== 'awaiting_answers' || !previous) return state
      return { ...state, answers: { ...state.answers, [action.questionId]: { ...previous, free_text: action.text } } }
    }
    case 'answer_start':
      return { ...state, phase: 'planning', timeline: [...state.timeline, { kind: 'user_answer', id: uid('ans'), text: action.summary }] }
    case 'answer_done':
      if (action.res.status === 'safety') {
        return { ...state, phase: 'ended', timeline: [...state.timeline, notice('safety', action.res.message)] }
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
    case 'round_start':
      return { ...state, phase: 'round_asking' }
    case 'round_questions':
      return {
        ...state,
        phase: 'round_answering',
        scheduleAnswers: {},
        timeline: [...state.timeline, { kind: 'schedule_round', id: uid('round'), roundId: action.roundId,
          round: action.round, questions: action.questions, source: action.source }],
      }
    case 'round_limit':
      return { ...replaceItems(state, action.items, 'accepted'), phase: 'reviewing' }
    case 'schedule_pick':
      if (state.phase !== 'round_answering') return state
      return { ...state, scheduleAnswers: { ...state.scheduleAnswers,
        [action.questionId]: { ...state.scheduleAnswers[action.questionId], question_id: action.questionId, option_id: action.optionId } } }
    case 'schedule_free_text': {
      const previous = state.scheduleAnswers[action.questionId]
      if (state.phase !== 'round_answering' || !previous) return state
      return { ...state, scheduleAnswers: { ...state.scheduleAnswers, [action.questionId]: { ...previous, free_text: action.text } } }
    }
    case 'round_working':
      return { ...state, phase: 'round_working' }
    case 'round_done': {
      if (action.res.status === 'safety') {
        return { ...state, phase: 'ended', timeline: [...state.timeline, notice('safety', action.res.message)] }
      }
      const res = action.res
      const next = replaceItems(state, res.alternatives, 'pending')
      return {
        ...next,
        phase: 'reviewing',
        timeline: next.timeline.map(step => step.kind === 'schedule_round' && !step.result
          ? { ...step, result: { updated: res.alternatives.length, source: res.source, preferences: res.detected_preferences } }
          : step),
      }
    }
    case 'start':
      return { ...state, phase: 'starting' }
    case 'started':
      return { ...state, phase: 'started', followUpAt: action.followUpAt }
    case 'failed': {
      // If starting failed (e.g. the calendar changed), let the student review timed items again.
      const plan = state.plan && action.backTo === 'reviewing' && state.phase === 'starting'
        ? {
            ...state.plan,
            status: Object.fromEntries(state.plan.items.map(i => [i.id, i.start ? 'pending' as ItemStatus : state.plan!.status[i.id]])),
          }
        : state.plan
      return { ...state, plan, phase: action.backTo, timeline: [...state.timeline, notice('error', action.message)] }
    }
  }
}

export function canSubmit(state: ReactiveState): boolean {
  const step = state.timeline.find(s => s.kind === 'questions')
  if (state.phase !== 'awaiting_answers' || step?.kind !== 'questions') return false
  return step.questions.every(q => {
    const answer = state.answers[q.id]
    if (!answer?.option_id) return false
    return answer.option_id !== 'other' || Boolean(answer.free_text?.trim())
  })
}

/** Items not yet marked feasible or not feasible. Continue needs every item marked. */
export function undecided(state: ReactiveState): number {
  if (!state.plan) return 0
  return Object.values(state.plan.status).filter(s => s === 'pending').length
}

export function infeasible(state: ReactiveState): string[] {
  if (!state.plan) return []
  return state.plan.items.filter(item => state.plan!.status[item.id] === 'infeasible').map(item => item.id)
}

export function canSendSchedule(state: ReactiveState): boolean {
  const step = [...state.timeline].reverse().find(s => s.kind === 'schedule_round')
  if (state.phase !== 'round_answering' || step?.kind !== 'schedule_round') return false
  return step.questions.every(q => {
    const answer = state.scheduleAnswers[q.id]
    if (!answer?.option_id) return false
    return !(answer.option_id === 'other' && q.allow_free_text && q.kind === 'why') || Boolean(answer.free_text?.trim())
  })
}
