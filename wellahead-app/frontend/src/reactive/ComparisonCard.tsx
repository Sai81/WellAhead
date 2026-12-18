import { formatDate, offsetDate } from '../api'
import { ContextMeasures } from './charts/ContextMeasures'
import { MetricTrend, PERIOD_LABELS } from './charts/MetricTrend'
import { NumbersTable } from './charts/ColumnChart'
import { formatChange, formatValue } from './format'
import type { Comparison, ContextMeasure } from './types'
import { LABELS, PERIOD, SUFFIX } from '../metrics'



/**
 * What changed first, then the rest in their usual order. Eight routines don't fit on screen at
 * once, so whichever ones moved have to be the ones you see without scrolling.
 */
function ordered(comparisons: Comparison[]): Comparison[] {
  return [...comparisons].sort((a, b) => Number(b.flagged) - Number(a.flagged))
}


function detail(item: Comparison): string {
  const missing = item.total_days - item.usable_days
  const recorded = `${item.usable_days} of ${item.total_days} ${PERIOD[item.metric]} recorded`
  if (item.status === 'no_usual') return 'Not enough history yet for Your usual.'
  if (item.status === 'too_few_days') return `${recorded}. At least ${item.required_days} needed to compare.`
  return `${formatChange(item)} · ${recorded}${missing ? ` · ${missing} missing, not counted` : ''}`
}

export function ComparisonCard({ window, comparisons, context = [] }: {
  window: { start_date: string; end_date: string }; comparisons: Comparison[]; context?: ContextMeasure[]
}) {
  const shown = ordered(comparisons)
  // Every routine shares one history window, so the first one's dates drive the rows and each
  // routine contributes a column. A routine whose history is a different length is left out
  // rather than silently misaligned against the dates.
  const dates = shown[0]?.history ?? []
  const aligned = shown.filter(item => item.history?.length === dates.length)
  const rows = dates.map((day, index) => [
    formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' }),
    ...aligned.map(item => {
      const value = item.history?.[index]?.value
      return value === null || value === undefined ? 'No record' : formatValue(item, value)
    }),
    PERIOD_LABELS[day.period],
  ])
  return <article className="panel rx-card" aria-labelledby="rx-changed">
    <div className="section-heading">
      <h2 id="rx-changed"><span className="rx-step">1</span> What changed</h2>
      <p className="muted small">
        {formatDate(window.start_date)} – {formatDate(offsetDate(window.end_date, -1))} compared with Your usual, or your goal where you set one
      </p>
    </div>
    <p className="mobile-swipe-hint">Swipe for more routines <span aria-hidden="true">→</span></p>
    <div className="rx-metrics" role="group" aria-label="Every routine, scroll for more"
      tabIndex={0}>
      {shown.map(item => {
        const tag = item.status !== 'compared' ? 'Can’t compare' : item.flagged ? 'Changed' : 'Steady'
        return <section key={item.metric} aria-label={LABELS[item.metric]}
          className={`rx-metric${item.flagged ? ' rx-flagged' : ''}`}>
          <div className="rx-metric-top"><span>{LABELS[item.metric]}</span><strong>{tag}</strong></div>
          <p className="rx-metric-value">
            {formatValue(item, item.recent)}
            <span> vs {item.basis} {formatValue(item, item.baseline)}{SUFFIX[item.unit]}</span>
          </p>
          <p className="muted small">{detail(item)}</p>
          <MetricTrend item={item} name={LABELS[item.metric]} numbers={false} />
        </section>
      })}
    </div>

    {/* One table for every routine instead of eight separate disclosures. Opening a single
        card's table stretched the whole scroller to its height and left the others sitting in
        empty space, and a reader comparing routines wants them side by side anyway. */}
    {rows.length > 0 && <NumbersTable caption="Every routine, day by day"
      headers={['Date', ...aligned.map(item => LABELS[item.metric]), 'Period']}
      rows={rows} />}
    <ContextMeasures items={context} />
  </article>
}
