import { useReducer } from 'react'
import { write, type Session } from '../api'
import { canSubmit, initialState, reducer, undecided, type Phase } from './reactiveState'
import type { ItemStatus } from './reactiveState'
import type { AnswerResponse, DiagnoseRequest, DiagnoseResponse, PlanItem, StartResponse } from './types'

const message = (problem: unknown, fallback: string) => (problem instanceof Error ? problem.message : fallback)

/** Connects the reducer to /api/v1/reactive. Components only call these handlers. */
export function useReactiveFlow(session: Session, referenceDays: 7 | 14 = 14) {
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
    const body = {
      ...(session.mode === 'demo' ? state.settings : { n_days: state.settings.n_days, clarify: state.settings.clarify }),
      reference_days: referenceDays,
    }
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

  async function startPlan() {
    if (!state.sessionId || undecided(state) > 0) return
    dispatch({ type: 'start' })
    const res = await call<StartResponse>('/start', { session_id: state.sessionId }, 'reviewing')
    if (res) dispatch({ type: 'started', res })
  }

  return {
    state,
    canSubmit: canSubmit(state),
    undecided: undecided(state),
    setSettings: (settings: Partial<DiagnoseRequest>) => dispatch({ type: 'settings', settings }),
    pick: (questionId: string, optionId: string) => dispatch({ type: 'pick', questionId, optionId }),
    setFreeText: (questionId: string, text: string) => dispatch({ type: 'free_text', questionId, text }),
    accept: (itemId: string) => dispatch({ type: 'item', itemId, status: 'accepted' }),
    // "Doesn't fit" hands the item to the schedule feedback loop (feedback/useScheduleLoop.ts).
    reject: (itemId: string) => dispatch({ type: 'item', itemId, status: 'infeasible' }),
    replaceItems: (items: PlanItem[], status: ItemStatus) => dispatch({ type: 'replace_items', items, status }),
    safety: (text: string) => dispatch({ type: 'safety', message: text }),
    problem: (text: string) => dispatch({ type: 'problem', message: text }),
    run,
    submitAnswers,
    startPlan,
  }
}

export type ReactiveFlow = ReturnType<typeof useReactiveFlow>
