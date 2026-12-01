import { useState } from 'react'
import { formatDate, offsetDate, type HealthDays } from './api'

const PREVIEW_SIZE = 4
const METRICS = ['steps', 'sleep'] as const
const METRIC_NAMES = { steps: 'Steps', sleep: 'Sleep' }

export function RecordsPanel({ health, timezone, loadFailed }: {
  health?: HealthDays; timezone: string; loadFailed: boolean
}) {
  const [showHistory, setShowHistory] = useState(false)
  const days = health ? [...health.days].reverse() : []
  const recorded = days.filter(day => day.steps !== null || day.sleep_minutes !== null)
  const rows = showHistory ? days : recorded.slice(0, PREVIEW_SIZE)
  const timestamp = new Intl.DateTimeFormat(undefined, { timeZone: timezone, dateStyle: 'medium', timeStyle: 'short' })

  return <section className="panel records-panel" aria-labelledby="records-title">
    <div className="section-heading">
      <div>
        <h2 id="records-title">Recent records</h2>
        {health && <p className="muted small">{formatDate(health.start_date)} – {formatDate(offsetDate(health.end_date, -1))}</p>}
      </div>
      {health && <button className="secondary" type="button" aria-expanded={showHistory}
        aria-controls="records-table" onClick={() => setShowHistory(!showHistory)}>
        {showHistory ? 'Hide history' : `View all ${days.length} days`}
      </button>}
    </div>
    {!health && <p className="empty" role="status">{loadFailed ? 'Records could not be loaded.' : 'Loading records…'}</p>}
    {health && <>
      <p className="record-counts small">
        <span><strong>{health.streams.steps.usable_days}</strong> {health.streams.steps.usable_days === 1 ? 'day' : 'days'} with steps</span>
        <span><strong>{health.streams.sleep.usable_days}</strong> {health.streams.sleep.usable_days === 1 ? 'night' : 'nights'} with sleep</span>
      </p>
      {METRICS.filter(metric => health.streams[metric].status === 'unavailable').map(metric =>
        <p key={metric} className="warning small" role="status">{METRIC_NAMES[metric]} refresh failed ({health.streams[metric].error_code}).</p>,
      )}
      <div id="records-table" className={showHistory ? 'records-scroll' : undefined}
        role={showHistory ? 'region' : undefined} aria-label={showHistory ? 'Daily record history' : undefined}
        tabIndex={showHistory ? 0 : undefined}>
        {rows.length ? <table>
          <thead><tr><th scope="col">Date</th><th scope="col">Steps</th><th scope="col">Sleep <span className="muted">(min)</span></th></tr></thead>
          <tbody>{rows.map(day => <tr key={day.date}>
            <th scope="row"><time dateTime={day.date}>{formatDate(day.date)}</time></th>
            <td>{day.steps?.toLocaleString() ?? <span className="muted">No record</span>}</td>
            <td>{day.sleep_minutes ?? <span className="muted">No record</span>}</td>
          </tr>)}</tbody>
        </table> : <p className="empty">No wearable records in this period.</p>}
      </div>
      {health.mode === 'live' && <details className="sync-details">
        <summary>Last checked</summary>
        <ul>{METRICS.map(metric => {
          const checked = health.streams[metric].last_success_at
          return <li key={metric}>{METRIC_NAMES[metric]} <span>{checked ? timestamp.format(new Date(checked)) : 'No successful fetch'}</span></li>
        })}</ul>
      </details>}
    </>}
  </section>
}
