import { useReducer } from 'react'
import { write, type Session } from '../api'
import type { ItemStatus } from '../reactive/reactiveState'
import type { PlanItem, StartResponse } from '../reactive/types'
import {
  canSubmit,
  initialState,
  reducer,
  undecided,
  type ProactivePhase,
} from './proactiveState'
import type { FeedbackResponse, LookAheadRequest, LookAheadResponse } from './types'

const message = (problem: unknown, fallback: string) => (problem instanceof Error ? problem.message : fallback)

/** Connects the reducer to /api/v1/proactive. Components only call these handlers. */
export function useProactiveFlow(session: Session, referenceDays: 7 | 14 = 14) {
  const [state, dispatch] = useReducer(reducer, initialState)

  async function call<T>(path: string, body: unknown, backTo: ProactivePhase): Promise<T | undefined> {
    try {
      return await write<T>('/proactive' + path, 'POST', session, body)
    } catch (problem) {
      dispatch({ type: 'failed', message: message(problem, 'Something went wrong.'), backTo })
      return undefined
    }
  }

  async function run() {
    dispatch({ type: 'look_start' })
    const body = {
      ...(session.mode === 'demo' ? state.settings : { n_days: state.settings.n_days, collect_feedback: state.settings.collect_feedback }),
      reference_days: referenceDays,
    }
    const res = await call<LookAheadResponse>('/look-ahead', body, 'ended')
    if (res) dispatch({ type: 'look_done', res })
  }

  async function submitFeedback() {
    const step = state.timeline.find(s => s.kind === 'anticipations')
    if (!state.sessionId || step?.kind !== 'anticipations' || !canSubmit(state)) return
    const feedback = step.anticipations.map(item => {
      const given = state.feedback[item.id]
      return { ...given, free_text: given.free_text?.trim() || undefined }
    })
    const summary = step.anticipations.map(item => {
      const given = state.feedback[item.id]
      const label = step.options.find(o => o.id === given.option_id)?.label ?? ''
      return given.free_text?.trim() ? `${label}: “${given.free_text.trim()}”` : label
    }).join(' · ')
    dispatch({ type: 'feedback_start', summary })
    const res = await call<FeedbackResponse>('/feedback', { session_id: state.sessionId, feedback }, 'ended')
    if (res) dispatch({ type: 'feedback_done', res })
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
    setSettings: (settings: Partial<LookAheadRequest>) => dispatch({ type: 'settings', settings }),
    pick: (anticipationId: string, optionId: string) => dispatch({ type: 'pick', anticipationId, optionId }),
    setFreeText: (anticipationId: string, text: string) => dispatch({ type: 'free_text', anticipationId, text }),
    accept: (itemId: string) => dispatch({ type: 'item', itemId, status: 'accepted' }),
    // "Doesn't fit" hands the item to the schedule feedback loop (feedback/useScheduleLoop.ts).
    reject: (itemId: string) => dispatch({ type: 'item', itemId, status: 'infeasible' }),
    replaceItems: (items: PlanItem[], status: ItemStatus) => dispatch({ type: 'replace_items', items, status }),
    safety: (text: string) => dispatch({ type: 'safety', message: text }),
    problem: (text: string) => dispatch({ type: 'problem', message: text }),
    run,
    submitFeedback,
    startPlan,
  }
}

export type ProactiveFlow = ReturnType<typeof useProactiveFlow>
