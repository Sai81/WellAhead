import { useEffect, useState } from 'react'
import { api, write, type Session } from '../api'

export type TimeWindow = 'morning' | 'midday' | 'afternoon' | 'evening'
export type Preference = { window: TimeWindow; stance: 'avoid' | 'prefer'; label: string; note?: string | null }
type Previous = Preference & { replaced_at: string; replaced_by: string | null }

const CHANGED = 'wellahead:timing-preferences'

/** Saved timing preferences, with a way to remove each. Hidden when there are none. */
export function TimingPreferences({ session }: { session: Session }) {
  const [saved, setSaved] = useState<Preference[]>([])
  const [previous, setPrevious] = useState<Previous[]>([])

  useEffect(() => {
    const load = () => api<{ preferences: Preference[]; previous?: Previous[] }>('/feedback/preferences')
      .then(res => { setSaved(res.preferences); setPrevious(res.previous ?? []) })
      .catch(() => { setSaved([]); setPrevious([]) })
    void load()
    window.addEventListener(CHANGED, load)
    return () => window.removeEventListener(CHANGED, load)
  }, [])

  async function remove(window_: TimeWindow) {
    await write(`/feedback/preferences/${window_}`, 'DELETE', session).catch(() => undefined)
    window.dispatchEvent(new Event(CHANGED))  // reloads, so the removed one shows as previous
  }

  // Only changes are listed as previous (the latest per part of the day), to keep this short.
  const changed = previous.filter(p => p.replaced_by)
    .filter((p, i, all) => all.findIndex(q => q.window === p.window) === i)
  if (!saved.length) return null
  return <section className="panel rx-card fb-saved" aria-label="Your timing preferences">
    <h2 className="small">Your timing preferences</h2>
    <p className="muted small">New plans and suggestions follow these.</p>
    <ul className="fb-pref-list">
      {saved.map(p => <li key={p.window} className="fb-pref" title={p.note ?? undefined}>
        {p.label}
        <button type="button" className="plain" aria-label={`Remove ${p.label}`} onClick={() => remove(p.window)}>✕</button>
      </li>)}
    </ul>
    {changed.length > 0 && <p className="muted small fb-previous">
      Before: {changed.map(p => `${p.label.toLowerCase()} (now ${p.replaced_by!.toLowerCase()})`).join(', ')}
    </p>}
  </section>
}


/** "Remember … for future plans?" with Save / No thanks. Saved ones show in the sidebar right away. */
export function RememberPreferences({ preferences, session, onDone }: {
  preferences: { window: string; stance: 'avoid' | 'prefer'; label: string; replaces?: string | null }[]
  session: Session
  onDone: (saved: boolean) => void
}) {
  const [problem, setProblem] = useState<string | null>(null)
  async function save() {
    try {
      for (const p of preferences) {
        await write('/feedback/preferences', 'POST', session, { window: p.window, stance: p.stance })
      }
      window.dispatchEvent(new Event(CHANGED))
      onDone(true)
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not save that preference.')
    }
  }
  return <div className="rx-remember" role="group" aria-label="Remember for future plans">
    <span>Remember <strong>{preferences.map(p => p.label.toLowerCase()).join(' and ')}</strong> for future plans?
      {preferences.filter(p => p.replaces).map(p =>
        <span key={p.window} className="muted small"> This changes your saved “{p.replaces!.toLowerCase()}”.</span>)}
    </span>
    <button type="button" className="rx-chip rx-small rx-on" onClick={save}>Save</button>
    <button type="button" className="rx-chip rx-small" onClick={() => onDone(false)}>No thanks</button>
    {problem && <p className="warning small" role="alert">{problem}</p>}
  </div>
}
