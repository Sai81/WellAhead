import { useEffect, useState } from 'react'
import { api, write, type Session } from '../api'

export type TimeWindow = 'morning' | 'midday' | 'afternoon' | 'evening'
export type Preference = { window: TimeWindow; stance: 'avoid' | 'prefer'; label: string; note?: string | null }

const CHANGED = 'wellahead:timing-preferences'

/** Saved timing preferences, with a way to remove each. Hidden when there are none. */
export function TimingPreferences({ session }: { session: Session }) {
  const [saved, setSaved] = useState<Preference[]>([])

  useEffect(() => {
    const load = () => api<{ preferences: Preference[] }>('/feedback/preferences')
      .then(res => setSaved(res.preferences)).catch(() => setSaved([]))
    void load()
    window.addEventListener(CHANGED, load)
    return () => window.removeEventListener(CHANGED, load)
  }, [])

  async function remove(window_: TimeWindow) {
    await write(`/feedback/preferences/${window_}`, 'DELETE', session).catch(() => undefined)
    setSaved(current => current.filter(p => p.window !== window_))
  }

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
  </section>
}


/** "Remember … for future plans?" with Save / No thanks. Saved ones show in the sidebar right away. */
export function RememberPreferences({ preferences, session, onDone }: {
  preferences: { window: string; stance: 'avoid' | 'prefer'; label: string }[]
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
    <span>Remember <strong>{preferences.map(p => p.label.toLowerCase()).join(' and ')}</strong> for future plans?</span>
    <button type="button" className="rx-chip rx-small rx-on" onClick={save}>Save</button>
    <button type="button" className="rx-chip rx-small" onClick={() => onDone(false)}>No thanks</button>
    {problem && <p className="warning small" role="alert">{problem}</p>}
  </div>
}
