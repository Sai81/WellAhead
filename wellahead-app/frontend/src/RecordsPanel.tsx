import { useState } from 'react'
import { formatDate, WINDOWS, type HealthDays, type Metric, type Unit, type Window } from './api'
import { formatMetric, path, series } from './charts'
import { FIELD, LABELS, METRIC_ORDER, formatMinutes } from './metrics'

/** Every routine, in the shared order. The panel scrolls, so the list isn't capped here. */
const METRICS: { id: Metric; name: string; value: (day: HealthDays['days'][number]) => number | null }[] =
  METRIC_ORDER.map(id => ({
    id,
    name: LABELS[id],
    value: day => (day as unknown as Record<string, number | null | undefined>)[FIELD[id]] ?? null,
  }))

const SIZE = { width: 760, height: 104, pad: 14 }

function average(values: (number | null)[]): number | null {
  const known = values.filter((value): value is number => value !== null)
  return known.length ? known.reduce((sum, value) => sum + value, 0) / known.length : null
}

function Trend({ name, metric, values, dates, unit }: {
  name: string; metric: Metric; values: (number | null)[]; dates: string[]; unit: Unit
}) {
  const usual = average(values)
  const { runs, gaps, usualY } = series(values, usual, SIZE)
  const latest = [...values].reverse().find(value => value !== null) ?? null
  // A clock time reads as a shift, not a percentage: waking an hour later than a 7:27 AM
  // baseline is "+13%", which says nothing. Everything else keeps the percentage.
  const clock = unit === 'clock_minutes'
  const moved = usual !== null && latest !== null ? latest - usual : null
  const change = usual !== null && latest !== null && usual !== 0
    ? ((latest - usual) / usual) * 100
    : null
  // `change` is null whenever the baseline is zero — a week with no workouts at all, say —
  // and a percentage of zero means nothing, so that case shows no delta rather than dividing.
  const delta = clock
    ? (moved === null ? null
      : Math.round(moved) === 0 ? 'about the same'
      : `${formatMinutes(moved)} ${moved < 0 ? 'earlier' : 'later'}`)
    : (change === null ? null : `${change >= 0 ? '+' : ''}${change.toFixed(0)}% latest`)
  const strong = clock ? Math.abs(moved ?? 0) >= 45 : Math.abs(change ?? 0) >= 10
  const missing = values.filter(value => value === null).length

  return <article className="trend" aria-label={name}>
    <div className="trend-head">
      <span className={`metric-dot metric-dot--${metric}`} aria-hidden="true" />
      <h3>{name}</h3>
      {usual !== null && <span className="muted small">usual {formatMetric(usual, unit)}</span>}
      {delta !== null && <span className={`trend-delta${strong ? ((moved ?? 0) < 0 ? ' is-down' : ' is-up') : ''}`}>
        {delta}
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
  const window = health ? health.days.slice(Math.max(0, health.days.length - days)) : []
  const dates = window.map(day => formatDate(day.date))
  const timestamp = new Intl.DateTimeFormat(undefined, { timeZone: timezone, dateStyle: 'medium', timeStyle: 'short' })

  return <section className="panel records-panel" aria-labelledby="records-title">
    <div className="section-heading">
      <div>
        <h2 id="records-title">Last {days} days</h2>
        {window.length > 0 && <p className="muted small">
          {formatDate(window[0].date)} – {formatDate(window[window.length - 1].date)}
        </p>}
      </div>
      <div className="window-toggle" role="group" aria-label="Days of history">
        {WINDOWS.map(choice => <button key={choice} type="button" className="window-option"
          aria-pressed={days === choice} onClick={() => setDays(choice)}>{choice}d</button>)}
      </div>
    </div>

    {!health && <p className="empty" role="status">{loadFailed ? 'Records could not be loaded.' : 'Loading records…'}</p>}

    {health && <>
      {METRICS.filter(metric => health.streams[metric.id]?.status === 'unavailable').map(metric =>
        <p key={metric.id} className="warning small" role="status">
          {metric.name} refresh failed ({health.streams[metric.id]?.error_code}).
        </p>,
      )}
      <p className="mobile-swipe-hint">Swipe for more trends <span aria-hidden="true">→</span></p>
      <div className="trend-scroll" tabIndex={0} role="region" aria-label="Daily trends">
        {METRICS.map(metric => <Trend key={metric.id} name={metric.name} metric={metric.id}
          unit={health.units[metric.id]} dates={dates}
          values={window.map(day => metric.value(day))} />)}
      </div>
      {health.mode === 'live' && <details className="sync-details">
        <summary>Last checked</summary>
        <ul>{METRICS.map(metric => {
          const checked = health.streams[metric.id]?.last_success_at
          return <li key={metric.id}>{metric.name} <span>{checked ? timestamp.format(new Date(checked)) : 'No successful fetch'}</span></li>
        })}</ul>
      </details>}
    </>}
  </section>
}
