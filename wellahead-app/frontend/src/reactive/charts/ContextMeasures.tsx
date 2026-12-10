import { useState } from 'react'
import { formatDate } from '../../api'
import { path, series } from '../../charts'
import { formatMinutes } from '../format'
import type { ContextMeasure } from '../types'
import { NumbersTable } from './ColumnChart'

const SIZE = { width: 300, height: 74, pad: 8 }
// Smallest range each chart shows, so ordinary day-to-day wobble stays small on screen.
const MIN_SPAN = { clock_minutes: 120, minutes: 30, bpm: 12 } as const

/** 1510 -> "1:10 AM". Bedtime counts from the evening before, so it can run past 1440. */
export function clock(minutes: number): string {
  const within = ((Math.round(minutes) % 1440) + 1440) % 1440
  const hours = Math.floor(within / 60)
  const rest = within % 60
  return `${hours % 12 || 12}:${String(rest).padStart(2, '0')} ${hours < 12 ? 'AM' : 'PM'}`
}

function show(item: ContextMeasure, value: number): string {
  if (item.unit === 'clock_minutes') return clock(value)
  if (item.unit === 'bpm') return `${Math.round(value)} bpm`
  return `${Math.round(value)} min`
}

function change(item: ContextMeasure): string {
  const delta = item.change
  if (delta === null) return 'Not enough days to compare'
  if (item.unit === 'clock_minutes') {
    if (Math.abs(delta) < 10) return 'About the same time'
    return `${formatMinutes(delta)} ${delta > 0 ? 'later' : 'earlier'}`
  }
  if (item.unit === 'bpm') return delta === 0 ? 'Same as usual' : `${delta > 0 ? '+' : '−'}${Math.abs(delta)} bpm`
  if (Math.abs(delta) < 3) return 'About the same'
  return `${Math.abs(delta)} min ${delta > 0 ? 'more' : 'fewer'}`
}

/** A small line from the start of Your usual to yesterday: recent days shaded, usual as a line. */
function Trend({ item }: { item: ContextMeasure }) {
  const [active, setActive] = useState<number | null>(null)
  const values = item.history.map(day => day.value)
  const { runs, gaps, usualY } = series(values, item.usual, SIZE, MIN_SPAN[item.unit])
  const step = values.length > 1 ? (SIZE.width - SIZE.pad * 2) / (values.length - 1) : 0
  const firstRecent = item.history.findIndex(day => day.period === 'recent')
  const x = (index: number) => SIZE.pad + index * step
  const hovered = active === null ? null : item.history[active]

  return <div className="cx-context-chart" onMouseLeave={() => setActive(null)}>
    <svg viewBox={`0 0 ${SIZE.width} ${SIZE.height}`} role="group" aria-label={`${item.label} each day`}>
      {firstRecent >= 0 && <rect className="cx-recent-band" x={x(firstRecent) - step / 2} y={0}
        width={SIZE.width - (x(firstRecent) - step / 2)} height={SIZE.height} />}
      {usualY !== null && <line className="cx-context-usual" x1={SIZE.pad} x2={SIZE.width - SIZE.pad} y1={usualY} y2={usualY} />}
      {gaps.map(gap => <circle key={`gap-${gap.mid.x}`} className="cx-missing" cx={gap.mid.x} cy={gap.mid.y} r={3} />)}
      {runs.map(run => run.length === 1
        ? <circle key={`dot-${run[0].x}`} className="cx-context-dot" cx={run[0].x} cy={run[0].y} r={2.5} />
        : <polyline key={`run-${run[0].x}`} className="cx-context-line" points={path(run)} />)}
      {item.history.map((day, index) => <rect key={day.date} className="cx-hit" tabIndex={0}
        x={x(index) - step / 2} y={0} width={Math.max(step, 4)} height={SIZE.height}
        aria-label={`${formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' })}: ${
          day.value === null ? 'no record' : show(item, day.value)}`}
        onMouseEnter={() => setActive(index)} onFocus={() => setActive(index)} onBlur={() => setActive(null)} />)}
    </svg>
    {hovered && active !== null && <div className="cx-tip" role="status"
      style={{ left: `${Math.min(80, Math.max(20, (x(active) / SIZE.width) * 100))}%`, top: 0 }}>
      {formatDate(hovered.date, { weekday: 'short', month: 'short', day: 'numeric' })} · {hovered.value === null ? 'No record' : show(item, hovered.value)}
    </div>}
  </div>
}

/**
 * The other measures Fitbit records. Shown so the student (and the agent) can see what else
 * moved, but they never trigger a check-in on their own. Resting heart rate is context only.
 */
export function ContextMeasures({ items }: { items: ContextMeasure[] }) {
  if (!items.length) return null
  return <section className="cx-context" aria-labelledby="rx-context">
    <div>
      <h3 id="rx-context">Also from your Fitbit</h3>
      <p className="muted small">For context: these don’t start a check-in on their own. Shaded = the days being checked; line = Your usual.</p>
    </div>
    <div className="cx-context-grid">
      {items.map(item => <section key={item.metric} className="cx-context-tile" aria-label={item.label}>
        <div className="rx-metric-top"><span>{item.label}</span><strong>{change(item)}</strong></div>
        <p className="cx-context-value">
          {item.recent === null ? '—' : show(item, item.recent)}
          {item.usual !== null && <span> vs usual {show(item, item.usual)}</span>}
        </p>
        <Trend item={item} />
        {item.metric === 'resting_hr' && <p className="muted small">Context only, never a health signal. From demo data: the app doesn’t request heart-rate access.</p>}
      </section>)}
    </div>
    <NumbersTable caption="Context measures each day" headers={['Date', ...items.map(i => i.label)]}
      rows={items[0].history.map((day, index) => [
        formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' }),
        ...items.map(item => {
          const value = item.history[index]?.value
          return value === null || value === undefined ? 'No record' : show(item, value)
        }),
      ])} />
  </section>
}
