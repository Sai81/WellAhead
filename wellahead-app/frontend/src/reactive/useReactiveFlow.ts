import { useReducer } from 'react'
import { write, type Session } from '../api'
import { canSendSchedule, canSubmit, infeasible, initialState, reducer, undecided, type Phase } from './reactiveState'
import type { AnswerResponse, DiagnoseRequest, DiagnoseResponse, ScheduleAlternativesResponse, ScheduleQuestionsResponse } from './types'

const message = (problem: unknown, fallback: string) => (problem instanceof Error ? problem.message : fallback)

/** Connects the reducer to /api/v1/reactive. Components only call these handlers. */
export function useReactiveFlow(session: Session) {
  const [state, dispatch] = useReducer(reducer, initialState)

  async function call<T>(path: string, body: unknown, backTo: Phase): Promise<T | undefined> {
    try {
      return await write<T>('/reactive' + path, 'POST', session, body)
    } catch (problem) {
      dispatch({ type: 'failed', message: message(problem, 'Something went wrong.'), backTo })
      return undefined
    }
  }

  async function run() {
    dispatch({ type: 'diagnose_start' })
    const body = session.mode === 'demo'
      ? state.settings
      : { n_days: state.settings.n_days, clarify: state.settings.clarify }
    const res = await call<DiagnoseResponse>('/diagnose', body, 'ended')
    if (res) dispatch({ type: 'diagnose_done', res })
  }

  async function submitAnswers() {
    const step = state.timeline.find(s => s.kind === 'questions')
    if (!state.sessionId || step?.kind !== 'questions' || !canSubmit(state)) return
    const answers = step.questions.map(q => {
      const answer = state.answers[q.id]
      return { ...answer, free_text: answer.free_text?.trim() || undefined }
    })
    const summary = step.questions.map(q => {
      const answer = state.answers[q.id]
      const label = q.options.find(o => o.id === answer.option_id)?.label ?? ''
      return answer.free_text?.trim() ? `${label}: “${answer.free_text.trim()}”` : label
    }).join(' · ')
    dispatch({ type: 'answer_start', summary })
    const res = await call<AnswerResponse>('/answer', { session_id: state.sessionId, answers }, 'ended')
    if (res) dispatch({ type: 'answer_done', res })
  }

  /** Save the decision for plan feedback. A failed save never blocks the plan review. */
  function saveDecision(itemId: string, decision: 'accepted' | 'rejected', reasonId?: string, note?: string) {
    if (!state.sessionId) return Promise.resolve()
    return write('/feedback/decision', 'POST', session, {
      journey: 'reactive', session_id: state.sessionId, item_id: itemId, decision, reason_id: reasonId, note,
    }).catch(() => undefined)
  }

  /**
   * Continue: every item is marked. Any "Doesn't fit" starts a round of the schedule feedback
   * loop (questions about why, then new times). Everything feasible starts the plan.
   */
  async function continueReview() {
    if (!state.sessionId || undecided(state) > 0) return
    const ids = infeasible(state)
    if (!ids.length) return startPlan()
    dispatch({ type: 'round_start' })
    try {
      const res = await write<ScheduleQuestionsResponse>('/feedback/schedule/questions', 'POST', session,
        { session_id: state.sessionId, item_ids: ids })
      if (res.status === 'round_limit') dispatch({ type: 'round_limit', items: res.items })
      else dispatch({ type: 'round_questions', roundId: res.round_id, round: res.round, questions: res.questions, source: res.source })
    } catch (problem) {
      dispatch({ type: 'failed', message: message(problem, 'Couldn’t ask about those times.'), backTo: 'reviewing' })
    }
  }

  async function sendScheduleAnswers() {
    const step = [...state.timeline].reverse().find(s => s.kind === 'schedule_round')
    if (step?.kind !== 'schedule_round' || !canSendSchedule(state)) return
    const answers = step.questions.map(q => {
      const answer = state.scheduleAnswers[q.id]
      return { ...answer, free_text: answer.free_text?.trim() || undefined }
    })
    dispatch({ type: 'round_working' })
    try {
      const res = await write<ScheduleAlternativesResponse>(`/feedback/schedule/${step.roundId}/alternatives`, 'POST', session, { answers })
      dispatch({ type: 'round_done', res })
    } catch (problem) {
      dispatch({ type: 'failed', message: message(problem, 'Couldn’t find new times.'), backTo: 'round_answering' })
    }
  }

  async function startPlan() {
    if (!state.sessionId || undecided(state) > 0 || infeasible(state).length) return
    dispatch({ type: 'start' })
    const res = await call<{ follow_up_at: string }>('/start', { session_id: state.sessionId }, 'reviewing')
    if (res) dispatch({ type: 'started', followUpAt: res.follow_up_at })
  }

  return {
    state,
    canSubmit: canSubmit(state),
    undecided: undecided(state),
    setSettings: (settings: Partial<DiagnoseRequest>) => dispatch({ type: 'settings', settings }),
    pick: (questionId: string, optionId: string) => dispatch({ type: 'pick', questionId, optionId }),
    setFreeText: (questionId: string, text: string) => dispatch({ type: 'free_text', questionId, text }),
    accept: (itemId: string) => {
      void saveDecision(itemId, 'accepted')
      dispatch({ type: 'item', itemId, status: 'accepted' })
    },
    reject: (itemId: string) => dispatch({ type: 'item', itemId, status: 'infeasible' }),
    pickSchedule: (questionId: string, optionId: string) => dispatch({ type: 'schedule_pick', questionId, optionId }),
    setScheduleText: (questionId: string, text: string) => dispatch({ type: 'schedule_free_text', questionId, text }),
    canSendSchedule: canSendSchedule(state),
    infeasible: infeasible(state).length,
    run,
    submitAnswers,
    continueReview,
    sendScheduleAnswers,
    startPlan,
  }
}

export type ReactiveFlow = ReturnType<typeof useReactiveFlow>
