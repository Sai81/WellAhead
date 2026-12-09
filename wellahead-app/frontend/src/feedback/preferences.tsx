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

