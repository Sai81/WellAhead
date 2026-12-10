import { useState } from 'react'
import { formatDate, offsetDate, WINDOWS, type HealthDays, type Metric, type Window } from './api'
import { formatMetric, path, series } from './charts'

const METRICS: { id: Metric; name: string; value: (day: HealthDays['days'][number]) => number | null }[] = [
  { id: 'steps', name: 'Steps', value: day => day.steps },
  { id: 'sleep', name: 'Sleep', value: day => day.sleep_minutes },
]

const SIZE = { width: 760, height: 104, pad: 14 }

function average(values: (number | null)[]): number | null {
  const known = values.filter((value): value is number => value !== null)
  return known.length ? known.reduce((sum, value) => sum + value, 0) / known.length : null
}

function Trend({ name, metric, values, dates, unit }: {
  name: string; metric: Metric; values: (number | null)[]; dates: string[]; unit: 'steps' | 'minutes'
}) {
  const usual = average(values)
  const { runs, gaps, usualY } = series(values, usual, SIZE)
  const latest = [...values].reverse().find(value => value !== null) ?? null
  const change = usual !== null && latest !== null && usual !== 0
    ? ((latest - usual) / usual) * 100
    : null
  const missing = values.filter(value => value === null).length

  return <article className="trend" aria-label={name}>
    <div className="trend-head">
      <span className={`metric-dot metric-dot--${metric}`} aria-hidden="true" />
      <h3>{name}</h3>
      {usual !== null && <span className="muted small">usual {formatMetric(usual, unit)}</span>}
      {change !== null && <span className={`trend-delta${Math.abs(change) >= 10 ? (change < 0 ? ' is-down' : ' is-up') : ''}`}>
        {change >= 0 ? '+' : ''}{change.toFixed(0)}% latest
      </span>}
    </div>
    {runs.length === 0
      ? <p className="empty small">No {name.toLowerCase()} recorded in this period.</p>
      : <svg className="trend-chart" viewBox={`0 0 ${SIZE.width} ${SIZE.height}`} role="img"
          aria-label={`${name} across ${values.length} days, ${dates[0]} to ${dates[dates.length - 1]}${
            usual !== null ? `, averaging ${formatMetric(usual, unit)}` : ''}`}>
        {usualY !== null && <line x1={SIZE.pad} y1={usualY} x2={SIZE.width - SIZE.pad} y2={usualY}
          className="trend-usual" />}
        {gaps.map(gap => <line key={`gap-${gap.from.x}`} x1={gap.from.x} y1={gap.from.y}
          x2={gap.to.x} y2={gap.to.y} className="trend-gap" />)}
        {runs.map(run => run.length === 1
          ? <circle key={`dot-${run[0].x}`} cx={run[0].x} cy={run[0].y} r={3.5} className={`trend-point trend-point--${metric}`} />
          : <polyline key={`run-${run[0].x}`} points={path(run)} className={`trend-line trend-line--${metric}`} />)}
        {gaps.map(gap => <circle key={`mid-${gap.mid.x}`} cx={gap.mid.x} cy={gap.mid.y} r={4}
          className="trend-missing" />)}
      </svg>}
    {missing > 0 && <p className="muted small">
      {missing} {missing === 1 ? 'day has' : 'days have'} no record — the line breaks rather than joining across.
    </p>}
  </article>
}

export function RecordsPanel({ health, timezone, loadFailed }: {
  health?: HealthDays; timezone: string; loadFailed: boolean
}) {
  const [days, setDays] = useState<Window>(14)
  const [showHistory, setShowHistory] = useState(false)
  const window = health ? health.days.slice(Math.max(0, health.days.length - days)) : []
  const dates = window.map(day => formatDate(day.date))
  const historyDays = health ? [...health.days].reverse() : []
  const recordedDays = historyDays.filter(day => day.steps !== null || day.sleep_minutes !== null)
  const rows = showHistory ? historyDays : recordedDays.slice(0, 4)
  const timestamp = new Intl.DateTimeFormat(undefined, { timeZone: timezone, dateStyle: 'medium', timeStyle: 'short' })

  return <section className="panel records-panel" aria-labelledby="records-title">
    <div className="section-heading">
      <div>
        <h2 id="records-title">Recent records</h2>
        {health && <p className="muted small">
          {formatDate(health.start_date)} – {formatDate(offsetDate(health.end_date, -1))}
        </p>}
      </div>
      <div className="records-actions">
        {health && <button className="secondary" type="button" aria-expanded={showHistory}
          aria-controls="records-table" onClick={() => setShowHistory(!showHistory)}>
          {showHistory ? 'Hide history' : `View all ${historyDays.length} days`}
        </button>}
        <div className="window-toggle" role="group" aria-label="Days of history">
          {WINDOWS.map(choice => <button key={choice} type="button" className="window-option"
            aria-pressed={days === choice} onClick={() => setDays(choice)}>{choice}d</button>)}
        </div>
      </div>
    </div>

    {!health && <p className="empty" role="status">{loadFailed ? 'Records could not be loaded.' : 'Loading records…'}</p>}

    {health && <>
      {METRICS.filter(metric => health.streams[metric.id].status === 'unavailable').map(metric =>
        <p key={metric.id} className="warning small" role="status">
          {metric.name} refresh failed ({health.streams[metric.id].error_code}).
        </p>,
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
      <details className="trend-details">
        <summary>Trends · last {days} days</summary>
        <div className="trend-scroll" tabIndex={0} role="region" aria-label="Daily trends">
          {METRICS.map(metric => <Trend key={metric.id} name={metric.name} metric={metric.id}
            unit={health.units[metric.id]} dates={dates}
            values={window.map(day => metric.value(day))} />)}
        </div>
      </details>
      {health.mode === 'live' && <details className="sync-details">
        <summary>Last checked</summary>
        <ul>{METRICS.map(metric => {
          const checked = health.streams[metric.id].last_success_at
          return <li key={metric.id}>{metric.name} <span>{checked ? timestamp.format(new Date(checked)) : 'No successful fetch'}</span></li>
        })}</ul>
      </details>}
    </>}
  </section>
}
