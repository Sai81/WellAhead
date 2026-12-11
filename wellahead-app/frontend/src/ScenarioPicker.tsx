import { useEffect, useState } from 'react'
import { api, write, type Session } from './api'

type Scenario = { id: string; name: string; summary: string; expect: string }
type Listing = { chosen: string | null; dataset: boolean; scenarios: Scenario[] }

/**
 * Demo mode only: choose which disruption the synthetic data shows. The choice is stored for
 * this browser on the server, so the dashboard, Back on track and Look ahead all switch together.
 */
export function ScenarioPicker({ session, onChanged }: { session: Session; onChanged: () => void }) {
  const [listing, setListing] = useState<Listing>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    void api<Listing>('/demo/scenarios').then(setListing, problem => setError(problem.message))
  }, [])

  async function choose(id: string) {
    if (!listing) return
    setPending(true)
    setError('')
    try {
      const { chosen } = await write<{ chosen: string | null }>('/demo/scenario', 'PUT', session,
        { scenario: id || null })
      setListing({ ...listing, chosen })
      onChanged()
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Could not switch scenario.')
    } finally { setPending(false) }
  }

  const current = listing?.scenarios.find(item => item.id === listing.chosen)
  return <details className="connection scenario-picker">
    <summary className="badge">
      Synthetic demo data<span className="scenario-name">: {current?.name ?? (listing?.dataset ? 'semester dataset' : 'default sample')}</span>
    </summary>
    <div className="connection-menu">
      <h2>Demo scenario</h2>
      <label>Disruption to show
        <select value={listing?.chosen ?? ''} disabled={!listing || pending}
          onChange={event => void choose(event.target.value)}>
          <option value="">{listing?.dataset ? 'Semester dataset (dates from .env)' : 'Default sample data'}</option>
          {listing?.scenarios.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      {current && <>
        <p>{current.summary}</p>
        <p className="muted small"><strong>What to look for:</strong> {current.expect}</p>
      </>}
      <p className="muted small">Every page switches to this scenario. It’s remembered for this browser.</p>
      {error && <p role="alert">{error}</p>}
    </div>
  </details>
}
