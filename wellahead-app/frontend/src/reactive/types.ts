import type { TimingReason } from '../feedback/preferences'
// Shapes returned by /api/v1/reactive/* (backend/app/reactive.py).
import type { BusyCategory, Metric, Unit } from '../api'

export type Comparison = {
  metric: Metric
  unit: Unit
  recent: number | null
  usual: number | null
  goal: number | null
  baseline: number | null // what recent is compared with: the goal if set, else usual
  basis: 'goal' | 'usual'
  change: number | null // -0.37 = 37% below the baseline
  direction: 'lower' | 'higher' | null
  flagged: boolean
  status: 'compared' | 'no_usual' | 'too_few_days'
  usable_days: number
  total_days: number
  required_days: number
  daily: { date: string; value: number | null }[] // null = no record, never zero
  /** Plain difference from the baseline, in the metric's own unit. */
  shift: number | null
  history?: HistoryDay[] // start of Your usual to yesterday, for charts
  evidence_id: string
}

export type HistoryDay = { date: string; value: number | null; period: 'usual' | 'between' | 'recent' }

/** Bedtime, wake time, Active Zone Minutes, resting heart rate: charted, never flagged. */
export type ContextMeasure = {
  metric: 'bedtime' | 'wake_time' | 'active_zone_minutes' | 'resting_hr'
  label: string
  unit: 'clock_minutes' | 'minutes' | 'bpm'
  recent: number | null
  usual: number | null
  change: number | null // plain difference from usual (minutes, or bpm)
  usable_days: number
  total_days: number
  evidence_id: string
  history: HistoryDay[]
}

/**
 * One booked block. `category` and `title` come from demo data only — Google's freeBusy
 * endpoint returns times and nothing else, so on a real calendar both are absent and the
 * journey falls back to showing just the time.
 */
export type BusyBlock = { start: string; end: string; category?: BusyCategory; title?: string; source?: 'wellahead' }

export type DayBusy = { date: string; busy: BusyBlock[]; busy_minutes: number }

export type GroupedCalendar = {
  status: 'ready' | 'unavailable'
  error_code: string | null
  days: DayBusy[] | null
}

export type Question = {
  id: string
  text: string
  options: { id: string; label: string }[]
  allow_free_text: boolean
  evidence_refs: string[]
  why: string | null
}

// Who wrote a step: the language model, or the built-in rules (also used when the model fails).
export type Source = 'model' | 'rules'

export type Answer = { question_id: string; option_id: string; free_text?: string }

export type PlanItem = {
  id: string
  date: string
  start: string | null
  end: string | null
  repeat: 'once' | 'daily'
  title: string
  rationale: string
  evidence_refs: string[]
  revised: boolean
  needs_calendar_check: boolean
  // Set on an alternative from the schedule feedback loop.
  replaces?: string
  com_b?: 'capability' | 'opportunity' | 'motivation'
  // Set when a saved timing preference couldn't be kept for this item.
  preference_note?: string
}

/** A schedule feedback question: why a time isn't feasible, with COM-B-tagged options. */
export type ScheduleQuestion = {
  id: string
  item_id: string
  kind: 'why' | 'when'
  text: string
  options: { id: string; label: string; com_b: 'capability' | 'opportunity' | 'motivation' | 'other' }[]
  allow_free_text: boolean
}

export type ScheduleQuestionsResponse =
  | { status: 'questions'; round_id: string; round: number; questions: ScheduleQuestion[]; source: Source }
  | { status: 'round_limit'; round: number; items: PlanItem[] }


export type ScheduleAlternativesResponse =
  | { status: 'alternatives'; round: number; alternatives: PlanItem[]; source: Source; timing_reasons: TimingReason[] }
  | { status: 'safety'; message: string }

export type Plan = {
  window: { start_date: string; end_date: string }
  calendar: GroupedCalendar
  items: PlanItem[]
  dropped: number
  source: Source
}

type DateWindow = { start_date: string; end_date: string }
type Evidence = {
  window: DateWindow
  reference: DateWindow & { reference_days?: number }
  comparisons: Comparison[]
  context_measures?: ContextMeasure[]
}

export type DiagnoseResponse = Evidence & (
  | { status: 'questions'; session_id: string; past_calendar: GroupedCalendar; questions: Question[]; questions_source: Source }
  | { status: 'plan'; session_id: string; past_calendar: GroupedCalendar; plan: Plan }
  | { status: 'no_change'; message: string }
  | { status: 'insufficient_data'; message: string }
)

export type AnswerResponse = { status: 'plan'; plan: Plan } | { status: 'safety'; message: string }

export type StartResponse = { status: 'started'; follow_up_at: string; calendar_events_added?: number }

export type DiagnoseRequest = {
  n_days: number
  reference_days?: 7 | 14
  clarify: boolean
  health_scenario?: 'routine' | 'sparse'
  calendar_scenario?: 'busy' | 'empty' | 'denied'
}
