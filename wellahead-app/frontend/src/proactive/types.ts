// Shapes returned by /api/v1/proactive/* (backend/app/proactive.py).
import type { Metric } from '../api'
import type { GroupedCalendar, Plan, Source } from '../reactive/types'

export type Baseline = {
  metric: Metric
  unit: 'steps' | 'minutes'
  usual: number | null
  goal: number | null
  baseline: number | null // what the plan is measured against: the goal if set, else usual
  basis: 'goal' | 'usual'
  usable_days: number
  required_days: number
  source_status: 'ready' | 'not_fetched' | 'unavailable' | 'partial'
  evidence_id: string
}

/** How booked one day ahead is. open_minutes counts unbooked time from 8 AM to 8 PM only. */
export type DayLoad = {
  date: string
  weekday: string
  busy_minutes: number
  first_start: string | null
  last_end: string | null
  open_minutes: number
  longest_gap_minutes: number
}

/** Patterns the backend computed from the calendar, so the reasoning can be checked against them. */
export type Signals = {
  heavy_days: string[]
  late_days: string[]
  early_days: string[]
  squeezed_days: string[]
  average_busy_minutes: number | null
  busier_than_average_days: string[]
}

/** One baseline that could slip over the window, with the days and the reasoning shown. */
export type Anticipation = {
  id: string
  metric: Metric
  dates: string[]
  reasoning: string
  evidence_refs: string[]
}

export type FeedbackOption = { id: string; label: string }

export type Feedback = { anticipation_id: string; option_id: string; free_text?: string }

type DateWindow = { start_date: string; end_date: string }
type Evidence = { window: DateWindow; reference: DateWindow; baselines: Baseline[] }
type Ahead = Evidence & { upcoming_calendar: GroupedCalendar; day_load: DayLoad[]; signals: Signals }

export type LookAheadResponse =
  | (Ahead & {
      status: 'anticipations'
      session_id: string
      anticipations: Anticipation[]
      anticipations_source: Source
      feedback_options: FeedbackOption[]
      dropped: number
    })
  | (Ahead & {
      status: 'plan'
      session_id: string
      anticipations: Anticipation[]
      anticipations_source: Source
      plan: Plan
      dropped: number
    })
  | (Ahead & { status: 'steady'; message: string; dropped: number })
  | (Evidence & { upcoming_calendar: GroupedCalendar; status: 'calendar_unavailable'; message: string })
  | (Evidence & { status: 'insufficient_baselines'; message: string })

export type FeedbackResponse =
  | { status: 'plan'; plan: Plan }
  | { status: 'safety'; message: string }
  | { status: 'dismissed'; message: string }

export type LookAheadRequest = {
  n_days: number
  collect_feedback: boolean
  health_scenario?: 'routine' | 'sparse'
  calendar_scenario?: 'week_ahead' | 'busy' | 'empty' | 'denied'
}
