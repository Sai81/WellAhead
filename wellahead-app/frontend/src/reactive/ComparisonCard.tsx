import { formatDate, offsetDate } from '../api'
import { ContextMeasures } from './charts/ContextMeasures'
import { MetricTrend } from './charts/MetricTrend'
import { formatChange, formatValue } from './format'
import type { Comparison, ContextMeasure } from './types'

const LABELS = { steps: 'Daily steps', sleep: 'Main sleep' }

function detail(item: Comparison): string {
  const missing = item.total_days - item.usable_days
  const recorded = `${item.usable_days} of ${item.total_days} ${item.metric === 'sleep' ? 'nights' : 'days'} recorded`
  if (item.status === 'no_usual') return 'Not enough history yet for Your usual.'
  if (item.status === 'too_few_days') return `${recorded}. At least ${item.required_days} needed to compare.`
  return `${formatChange(item)} · ${recorded}${missing ? ` · ${missing} missing, not counted` : ''}`
}

export function ComparisonCard({ window, comparisons, context = [] }: {
  window: { start_date: string; end_date: string }; comparisons: Comparison[]; context?: ContextMeasure[]
}) {
  return <article className="panel rx-card" aria-labelledby="rx-changed">
    <div className="section-heading">
      <h2 id="rx-changed"><span className="rx-step">1</span> What changed</h2>
      <p className="muted small">
        {formatDate(window.start_date)} – {formatDate(offsetDate(window.end_date, -1))} compared with Your usual, or your goal where you set one
      </p>
    </div>
    <div className="rx-metrics">
      {comparisons.map(item => {
        const tag = item.status !== 'compared' ? 'Can’t compare' : item.flagged ? 'Changed' : 'Steady'
        return <section key={item.metric} aria-label={LABELS[item.metric]}
          className={`rx-metric${item.flagged ? ' rx-flagged' : ''}`}>
          <div className="rx-metric-top"><span>{LABELS[item.metric]}</span><strong>{tag}</strong></div>
          <p className="rx-metric-value">
            {formatValue(item, item.recent)}
            <span> vs {item.basis} {formatValue(item, item.baseline)}{item.unit === 'steps' ? ' steps' : ''}</span>
          </p>
          <p className="muted small">{detail(item)}</p>
          <MetricTrend item={item} name={LABELS[item.metric]} />
        </section>
      })}
    </div>
    <ContextMeasures items={context} />
  </article>
}
