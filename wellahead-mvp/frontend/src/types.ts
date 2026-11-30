export type Availability = { date: string; start: string; end: string }
export type Settings = {
  adult_confirmed: boolean
  safety: 'none' | 'present' | 'unsure'
  willing: boolean
  duration_minutes: number
  timezone: string
  availability: Availability[]
  model_consent: boolean
}
export type Session = {
  authenticated: boolean
  mode: 'demo' | 'live' | 'test'
  csrf_token?: string
  user?: { id: string; settings: Settings }
  capabilities?: Record<string, unknown> & ModelCapabilities
}
export type ModelCapabilities = {
  model_backend?: 'ollama' | 'openai' | 'gemini' | 'disabled' | 'fake_model'
  model_name?: string
  model_location?: 'local' | 'external' | 'disabled' | 'test'
  model_configured?: boolean
  test_model?: boolean
}
export type Stream = { last_success: string | null; status?: string }
export type Connection = { status: string; streams: { steps: Stream; sleep: Stream }; mode: string; message?: string }
export type DailyRecord = { date: string; value: number | null; status: string; wear_coverage?: string; sleep_minutes?: number | null; sleep_status?: "observed" | "processing" | "missing"; metric?: string; provisional?: boolean }
export type PlanItem = {
  id: string; date: string; start?: string; end?: string; start_local?: string; end_local?: string
  starts_at?: string; ends_at?: string; start_utc?: string; end_utc?: string
  completion?: string; feasibility?: number; barrier?: string
  checkin?: { completion: string; feasibility: number; barrier?: string }
}
export type Candidate = { id: string; action_id: string; duration_minutes: number; items: PlanItem[]; guidance_ids?: string[] }
export type Plan = {
  id: string; state: string; revision: number; items: PlanItem[]; duration_minutes?: number
  action_id?: string; synthetic?: boolean; simulated?: boolean
  checkins?: Record<string, { completion: string; feasibility: number; barrier?: string }>
}
export type Assessment = {
  id: string; revision: number
  comparison: Record<string, unknown>
  decision: { status: string; reason_code: string; evidence_ids: string[]; guidance_ids: string[]; question_id?: string; candidate_id?: string }
  question?: { id: string; text: string; answers?: ({ value: string; label: string } | string)[]; options?: ({ value: string; label: string } | string)[] } | null
  candidates: Candidate[]
  explanation: string
  what_changed?: string
  processing_mode: string
  decision_source?: 'model' | 'unavailable'
  decision_reused?: boolean
  model_metrics?: {
    error_code?: string | null
    fallback?: boolean
    request_count?: number
  }
}
