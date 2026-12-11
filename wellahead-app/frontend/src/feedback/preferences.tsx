import { useEffect, useState } from 'react'
import { api, write, type Session } from '../api'
import './feedback.css'

/** Fired after a preference is saved or removed, so the profile panel reloads. */
export const PREFERENCES_CHANGED = 'wellahead:timing-preferences'

export type SavedPreference = {
  activity: string
  activity_label: string
  window: 'morning' | 'midday' | 'afternoon' | 'evening'
  days: string  // "every" or a weekday
  stance: 'prefer' | 'prefer_not'
  source?: 'asked' | 'learned'
  label: string
  replaces?: string | null
}
type Previous = SavedPreference & { replaced_at: string; replaced_by: string | null }

/** A reason about timing from the plan feedback loop, asked about once the plan is confirmed. */
export type TimingReason = {
  item_id: string
  title: string
  activity_label: string
  window: string
  weekday: string
  when: string     // "Tuesday midday"
  because: string  // "you'll be too tired then"
  preselect: HowOften
  conflicts: { weekday: string | null; daily: string | null }
}
type HowOften = 'one_off' | 'weekday' | 'daily'

export const lowerFirst = (text: string) => text.charAt(0).toLowerCase() + text.slice(1)
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/**
 * "Does any of this come up a lot?" after a plan is confirmed: one row per reason about timing,
 * each Just this time / Most <weekday>s / Most days. "Just this time" is preselected, so Done
 * alone saves nothing. Anything else saves "prefer not" for that activity.
 */
export function HowOftenBox({ reasons, session, onDone }: {
  reasons: TimingReason[]; session: Session; onDone: () => void
}) {
  const [answers, setAnswers] = useState<Record<string, HowOften>>(
    () => Object.fromEntries(reasons.map(r => [r.item_id, r.preselect])))
  const [saved, setSaved] = useState<SavedPreference[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  async function done() {
    setProblem(null)
    try {
      const out: SavedPreference[] = []
      for (const r of reasons) {
        const answer = answers[r.item_id]
        if (answer === 'one_off') continue
        out.push(await write<SavedPreference>('/feedback/preferences', 'POST', session, {
          title: r.title, window: r.window, days: answer === 'weekday' ? r.weekday : 'every',
          stance: 'prefer_not',
        }))
      }
      if (out.length) window.dispatchEvent(new Event(PREFERENCES_CHANGED))
      setSaved(out)
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not save that.')
    }
  }

  if (saved) {
    return <p className="fb-saved-note small" role="status">
      {saved.length
        ? <>Saved for future plans: {saved.map(p => lowerFirst(p.label)).join(', ')}. You can change this in your profile.</>
        : 'Got it, nothing saved.'}
      {' '}<button type="button" className="plain small" onClick={onDone}>Close</button>
    </p>
  }
  return <section className="fb-how-often" aria-label="Does any of this come up a lot?">
    <h3>Does any of this come up a lot?</h3>
    <ul>
      {reasons.map(r => {
        const answer = answers[r.item_id]
        const replaces = answer === 'one_off' ? null : r.conflicts[answer]
        const day = capital(r.weekday)
        const options: { id: HowOften; label: string }[] = [
          { id: 'one_off', label: 'Just this time' },
          { id: 'weekday', label: `Most ${day}s` },
          { id: 'daily', label: 'Most days' },
        ]
        return <li key={r.item_id}>
          <p>You said the <strong>{r.when} {lowerFirst(r.title)}</strong> won’t work because {r.because}.</p>
          <div className="rx-chips" role="group" aria-label={`How often for ${r.title}`}>
            {options.map(o => <button key={o.id} type="button" aria-pressed={answer === o.id}
              className={`rx-chip rx-small${answer === o.id ? ' rx-on' : ''}`}
              onClick={() => setAnswers({ ...answers, [r.item_id]: o.id })}>{o.label}</button>)}
          </div>
          {replaces && <p className="warning small">This changes your saved “{lowerFirst(replaces)}”.</p>}
        </li>
      })}
    </ul>
    {problem && <p className="warning small" role="alert">{problem}</p>}
    <button type="button" className="rx-primary" onClick={done}>Done</button>
  </section>
}

/** The profile button in the header. Opens "Your preferences". */
export function ProfileButton({ session }: { session: Session }) {
  return <details className="connection profile">
    <summary className="badge profile-button" aria-label="Your profile">
      <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" fill="currentColor">
        <circle cx="12" cy="8" r="4" /><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7z" />
      </svg>
    </summary>
    <div className="connection-menu profile-menu">
      <PreferencesPanel session={session} />
    </div>
  </details>
}

/** Current preferences grouped by activity, each removable, and a collapsed "Previous". */
export function PreferencesPanel({ session }: { session: Session }) {
  const [saved, setSaved] = useState<SavedPreference[]>([])
  const [previous, setPrevious] = useState<Previous[]>([])

  useEffect(() => {
    const load = () => api<{ preferences: SavedPreference[]; previous?: Previous[] }>('/feedback/preferences')
      .then(res => { setSaved(res.preferences); setPrevious(res.previous ?? []) })
      .catch(() => { setSaved([]); setPrevious([]) })
    void load()
    window.addEventListener(PREFERENCES_CHANGED, load)
    return () => window.removeEventListener(PREFERENCES_CHANGED, load)
  }, [])

  async function remove(p: SavedPreference) {
    await write(`/feedback/preferences/${encodeURIComponent(p.activity)}/${p.window}/${p.days}`,
      'DELETE', session).catch(() => undefined)
    window.dispatchEvent(new Event(PREFERENCES_CHANGED))  // reloads; it then shows under Previous
  }

  const groups = new Map<string, SavedPreference[]>()
  for (const p of saved) groups.set(p.activity_label, [...(groups.get(p.activity_label) ?? []), p])
  const short = (p: SavedPreference) => p.label.replace(` for ${p.activity_label}`, '')

  return <section className="fb-profile" aria-label="Your preferences">
    <h2>Your preferences</h2>
    {saved.length === 0
      ? <p className="muted small">None yet. When a time doesn’t work and it comes up a lot, or a time keeps working, it shows up here.</p>
      : <>
        <p className="muted small">New plans try these first. They’re never strict rules.</p>
        {[...groups].map(([activity, list]) => <div key={activity} className="fb-pref-group">
          <h3>{capital(activity)}</h3>
          <ul className="fb-pref-list">
            {list.map(p => <li key={`${p.window}-${p.days}`} className={`fb-pref fb-${p.stance}`}>
              <span>{short(p)}{p.source === 'learned' && <span className="muted"> · learned from what worked</span>}</span>
              <button type="button" className="plain" aria-label={`Remove ${p.label}`} onClick={() => remove(p)}>✕</button>
            </li>)}
          </ul>
        </div>)}
      </>}
    {previous.length > 0 && <details className="fb-previous">
      <summary className="small">Previous ({previous.length})</summary>
      <ul>
        {previous.map((p, i) => <li key={i} className="small">
          {p.label} <span className="muted">→ {p.replaced_by ? lowerFirst(p.replaced_by) : 'removed'}</span>
        </li>)}
      </ul>
    </details>}
  </section>
}
