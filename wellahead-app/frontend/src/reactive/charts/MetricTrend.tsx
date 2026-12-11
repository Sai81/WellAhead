import { formatDate } from '../../api'
import { SUFFIX, formatReading, formatTick } from '../../metrics'
import type { Comparison, HistoryDay } from '../types'
import { ColumnChart, NumbersTable, type Column, type Tone } from './ColumnChart'

const TONE: Record<HistoryDay['period'], Tone> = { recent: 'accent', usual: 'context', between: 'faint' }
export const PERIOD_LABELS: Record<HistoryDay['period'], string> = {
  recent: 'recent days', usual: 'Your usual period', between: 'between the two',
}

/** Every routine reads in its own unit: a bedtime is a clock time, not a count of steps. */
function formatAmount(item: Comparison, value: number): string {
  return `${formatReading(value, item.unit)}${SUFFIX[item.unit]}`
}

function tick(item: Comparison, value: number): string {
  return formatTick(value, item.unit)
}

/** Every day from the start of Your usual to yesterday, recent days highlighted, usual as a line. */
export function MetricTrend({ item, name, numbers = true }: {
  item: Comparison; name: string; /** Off where one shared table covers every routine. */ numbers?: boolean
}) {
  const history = item.history
  if (!history?.length) return null

  const columns: Column[] = history.map(day => ({
    key: day.date,
    value: day.value,
    tone: TONE[day.period],
    tip: `${formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' })} · `
      + (day.value === null ? 'No record' : formatAmount(item, day.value)),
  }))
  const firstRecent = history.find(day => day.period === 'recent')
  const xLabels: Record<string, string> = { [history[0].date]: formatDate(history[0].date) }
  if (firstRecent) xLabels[firstRecent.date] = formatDate(firstRecent.date)
  const lines = [
    ...(item.usual !== null ? [{ value: item.usual, label: `Your usual ${formatAmount(item, item.usual).replace(' steps', '')}`, tone: 'ink' as const }] : []),
    ...(item.goal !== null ? [{ value: item.goal, label: `Goal ${formatAmount(item, item.goal).replace(' steps', '')}`, tone: 'muted' as const }] : []),
  ]
  const hasBetween = history.some(day => day.period === 'between')
  const hasMissing = history.some(day => day.value === null)

  return <div className="cx-trend">
    <ColumnChart columns={columns} lines={lines} height={130} xLabels={xLabels}
      formatTick={value => tick(item, value)} label={`${name} each day, last ${history.length} days`} />
    <div className="cx-legend" aria-hidden="true">
      <span><i className="cx-swatch cx-bg-accent" />Last {item.total_days} days</span>
      <span><i className="cx-swatch cx-bg-context" />Your usual period</span>
      {hasBetween && <span><i className="cx-swatch cx-bg-faint" />In neither</span>}
      {hasMissing && <span><i className="cx-ring" />No record</span>}
    </div>
    {numbers && <NumbersTable caption={`${name} each day`} headers={['Date', name, 'Period']}
      rows={history.map(day => [
        formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' }),
        day.value === null ? 'No record' : formatAmount(item, day.value),
        PERIOD_LABELS[day.period],
      ])} />}
  </div>
}
