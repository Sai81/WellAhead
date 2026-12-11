import { formatDate } from '../../api'
import { formatMinutes, localHours } from '../format'
import type { Comparison, DayBusy } from '../types'
import { ColumnChart, NumbersTable, type Column } from './ColumnChart'
import { LABELS, formatReading } from '../../metrics'
import type { Unit } from '../../api'

const DAY_START = 8 // "waking day" for the booked-time meter: 8 AM–8 PM, as in the plan's open gaps
const DAY_END = 20
const BUSY_DAY_MINUTES = 240 // matches the backend's "busiest days" threshold

/** Minutes booked between 8 AM and 8 PM on one day. */
function bookedInDay(day: DayBusy): number {
  return day.busy.reduce((total, block) => {
    const start = Math.max(DAY_START, localHours(block.start))
    const end = Math.min(DAY_END, block.end.slice(0, 10) > day.date ? 24 : localHours(block.end))
    return total + Math.max(0, end - start) * 60
  }, 0)
}

const average = (values: number[]) => values.length ? values.reduce((a, b) => a + b, 0) / values.length : null

/** Axis ticks are shorter than a full reading: an hour mark, a thousands mark, or the number. */
function tickFor(value: number, unit: Unit): string {
  if (unit === 'minutes' || unit === 'clock_minutes') return `${Math.round(value / 60)}h`
  if (unit === 'steps' || unit === 'kcal') return `${Math.round(value / 100) / 10}k`
  return String(Math.round(value))
}


export function CalendarInsights({ days, comparisons }: { days: DayBusy[]; comparisons: Comparison[] }) {
  const booked = days.reduce((total, day) => total + bookedInDay(day), 0)
  const share = Math.round(booked / (days.length * (DAY_END - DAY_START) * 60) * 100)
  const ranked = [...days].sort((a, b) => b.busy_minutes - a.busy_minutes)
  const most = ranked[0]?.busy_minutes ?? 0
  const busyDates = new Set(days.filter(d => d.busy_minutes >= BUSY_DAY_MINUTES).map(d => d.date))
  const weekday = (date: string) => formatDate(date, { weekday: 'short' })

  const rows = [
    {
      name: 'Busy time', unit: 'hours',
      values: days.map(d => ({ date: d.date, value: d.busy_minutes as number | null })),
      show: (v: number) => formatMinutes(v),
      tick: (v: number) => `${Math.round(v / 60)}h`,
    },
    ...comparisons.filter(c => c.daily.length === days.length).map(c => ({
      name: LABELS[c.metric],
      unit: c.unit,
      values: c.daily,
      show: (v: number) => formatReading(v, c.unit),
      tick: (v: number) => tickFor(v, c.unit),
    })),
  ]

  // A plain description of what lines up with busy days. Not a cause, and not used for advice.
  const steps = comparisons.find(c => c.metric === 'steps')
  const onBusy = average((steps?.daily ?? []).filter(d => busyDates.has(d.date) && d.value !== null).map(d => d.value!))
  const onOther = average((steps?.daily ?? []).filter(d => !busyDates.has(d.date) && d.value !== null).map(d => d.value!))

  return <>
    <div className="cx-two cx-section">
      <section className="cx-meter" aria-label="Share of your day that was booked">
        <h3>Booked between 8 AM and 8 PM</h3>
        <div className="cx-meter-head">
          <strong>{share}%</strong>
          <span className="muted small">{formatMinutes(booked)} of {days.length * (DAY_END - DAY_START)}h</span>
        </div>
        <div className="cx-meter-track" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={share}
          aria-label={`${share}% booked`}>
          <div className="cx-meter-fill" style={{ width: `${Math.min(100, share)}%` }} />
        </div>
        <p className="muted small">Busy and booked aren’t the same as unavailable: a block could be a meal or a commute.</p>
      </section>

      <section aria-label="Busiest days, most booked first">
        <h3>Busiest days</h3>
        <ol className="cx-ranked">
          {ranked.map((day, i) => <li key={day.date}>
            <span className={i === 0 && most > 0 ? 'cx-top' : undefined}>
              {formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' })}
            </span>
            <div className="cx-track">
              {day.busy_minutes > 0 && <div className="cx-fill" style={{ width: `${day.busy_minutes / most * 100}%` }} />}
            </div>
            {day.busy_minutes > 0
              ? <strong>{formatMinutes(day.busy_minutes)}</strong>
              : <span className="cx-none small">Free</span>}
          </li>)}
        </ol>
      </section>
    </div>

    {rows.length > 1 && <section className="cx-section" aria-label="Busy time beside every routine, day by day">
      <h3>Busy time next to each routine</h3>
      <p className="muted small">
        Each row has its own scale. {busyDates.size > 0
          ? <>Days with 4h or more booked are highlighted in every row.</>
          : <>No day had 4h or more booked.</>}
        {onBusy !== null && onOther !== null && <> On those days you averaged {Math.round(onBusy).toLocaleString()} steps,
          against {Math.round(onOther).toLocaleString()} on the others.</>}
      </p>
      <div className="cx-multiples">
        {rows.map((row, r) => {
          const columns: Column[] = row.values.map(d => ({
            key: d.date,
            value: d.value,
            tone: busyDates.has(d.date) ? 'accent' : 'context',
            tip: `${formatDate(d.date, { weekday: 'short', month: 'short', day: 'numeric' })} · ${row.name}: ${d.value === null ? 'no record' : row.show(d.value)}`,
          }))
          const known = row.values.map(d => d.value).filter((v): v is number => v !== null)
          const avg = average(known)
          const last = r === rows.length - 1
          return <div key={row.name} className="cx-row">
            <div className="cx-row-label"><strong>{row.name}</strong>{avg !== null && `avg ${row.show(avg)}`}</div>
            <ColumnChart compact columns={columns} height={last ? 74 : 56} label={`${row.name} each day`}
              xLabels={last ? Object.fromEntries(row.values.map(d => [d.date, weekday(d.date)])) : {}}
              formatTick={row.tick} />
          </div>
        })}
      </div>
      <NumbersTable caption="Busy time and every routine, day by day"
        headers={['Day', ...rows.map(r => r.name)]}
        rows={days.map((day, i) => [
          formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' }),
          ...rows.map(row => {
            const value = row.values[i]?.value
            return value === null || value === undefined ? 'No record' : row.show(value)
          }),
        ])} />
    </section>}
  </>
}
