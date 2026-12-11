import { useEffect, useState } from 'react'
import { write, type Session } from '../api'
import type { TimingReason } from './preferences'
import type { ItemStatus, Phase } from '../reactive/reactiveState'
import type {
  Answer, PlanItem, ScheduleAlternativesResponse, ScheduleQuestion,
  ScheduleQuestionsResponse, Source,
} from '../reactive/types'

type LoopPhase = 'idle' | 'asking' | 'answering' | 'working'
export type Round = { id: string; number: number; questions: ScheduleQuestion[]; source: Source }

const message = (problem: unknown, fallback: string) => (problem instanceof Error ? problem.message : fallback)

/**
 * The schedule feedback loop, shared by both journeys' plan cards.
 *
 * e) each item is marked Looks good / Doesn't fit, i) Continue:
 *   j) everything fits -> `onStartPlan` (the journey ends),
 *   k) anything doesn't -> a) b) COM-B questions about why, under those items,
 *   c) d) answers -> new times replace those items (`onReplace`), back to e).
 * Reasons about timing are collected across rounds and asked about once, after the plan is
 * confirmed ("Does any of this come up a lot?").
 */
export function useScheduleLoop({ journey, session, sessionId, items, status, onReplace, onStartPlan, onSafety, onProblem }: {
  journey: 'reactive' | 'proactive'
  session: Session
  sessionId: string | null
  items: PlanItem[]
  status: Record<string, ItemStatus>
  onReplace: (items: PlanItem[], status: ItemStatus) => void
  onStartPlan: () => void
  onSafety: (message: string) => void
  onProblem: (message: string) => void
}) {
  const [phase, setPhase] = useState<LoopPhase>('idle')
  const [round, setRound] = useState<Round | null>(null)
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [roundsDone, setRoundsDone] = useState(0)
  const [timingReasons, setTimingReasons] = useState<TimingReason[]>([])

  // A new check-in or look-ahead starts a fresh loop.
  useEffect(() => {
    setPhase('idle'); setRound(null); setAnswers({}); setRoundsDone(0); setTimingReasons([])
  }, [sessionId])

  const undecided = items.filter(item => (status[item.id] ?? 'pending') === 'pending').length
  const infeasible = items.filter(item => status[item.id] === 'infeasible').map(item => item.id)
  const canSend = phase === 'answering' && Boolean(round) && round!.questions.every(q => {
    const answer = answers[q.id]
    if (!answer?.option_id) return false
    return !(answer.option_id === 'other' && q.allow_free_text && q.kind === 'why') || Boolean(answer.free_text?.trim())
  })

  async function continueReview() {
    if (!sessionId || undecided > 0 || phase !== 'idle') return
    if (!infeasible.length) return onStartPlan()
    setPhase('asking')
    try {
      const res = await write<ScheduleQuestionsResponse>('/feedback/schedule/questions', 'POST', session,
        { journey, session_id: sessionId, item_ids: infeasible })
      if (res.status === 'round_limit') {
        onReplace(res.items, 'accepted')
        setPhase('idle')
        return
      }
      setRound({ id: res.round_id, number: res.round, questions: res.questions, source: res.source })
      setAnswers({})
      setPhase('answering')
    } catch (problem) {
      setPhase('idle')
      onProblem(message(problem, 'Couldn’t ask about those times.'))
    }
  }

  async function send() {
    if (!round || !canSend) return
    setPhase('working')
    try {
      const res = await write<ScheduleAlternativesResponse>(`/feedback/schedule/${round.id}/alternatives`, 'POST', session, {
        answers: round.questions.map(q => ({ ...answers[q.id], free_text: answers[q.id].free_text?.trim() || undefined })),
      })
      setRound(null)
      setPhase('idle')
      if (res.status === 'safety') return onSafety(res.message)
      onReplace(res.alternatives, 'pending')
      setRoundsDone(res.round)
      // Collected across rounds; one row per activity, part of the day and day (the latest wins).
      const key = (r: TimingReason) => `${r.activity_label}|${r.window}|${r.weekday}`
      setTimingReasons(current => [
        ...current.filter(r => !res.timing_reasons.some(n => key(n) === key(r))),
        ...res.timing_reasons,
      ])
    } catch (problem) {
      setPhase('answering')
      onProblem(message(problem, 'Couldn’t find new times.'))
    }
  }

  return {
    round: phase === 'answering' || phase === 'working' ? round : null,
    answers,
    canSend,
    undecided,
    infeasible: infeasible.length,
    roundsDone,
    timingReasons,
    /** The plan card's phase while the loop is busy; otherwise the journey's own phase. */
    phaseFor: (journeyPhase: Phase): Phase => (
      phase === 'asking' ? 'round_asking' : phase === 'answering' ? 'round_answering'
        : phase === 'working' ? 'round_working' : journeyPhase),
    pick: (questionId: string, optionId: string) => setAnswers(current => ({
      ...current, [questionId]: { ...current[questionId], question_id: questionId, option_id: optionId },
    })),
    setText: (questionId: string, text: string) => setAnswers(current => (
      current[questionId] ? { ...current, [questionId]: { ...current[questionId], free_text: text } } : current)),
    clearTimingReasons: () => setTimingReasons([]),
    continueReview,
    send,
  }
}

export type ScheduleLoop = ReturnType<typeof useScheduleLoop>
