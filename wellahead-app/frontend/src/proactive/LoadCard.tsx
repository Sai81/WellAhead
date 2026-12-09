import { formatDate, offsetDate } from '../api'
import { formatMinutes, localHours } from '../reactive/format'
import type { GroupedCalendar } from '../reactive/types'
import type { Baseline, DayLoad, Signals } from './types'

const FIRST_HOUR = 8
const LAST_HOUR = 22
const LABELS = { steps: 'steps', sleep: 'sleep' }

/** The strongest thing the backend noticed about a day, or nothing if it looks ordinary. */
function tag(date: string, signals: Signals): string | null {
  if (signals.squeezed_days.includes(date)) return 'Little room'
  if (signals.late_days.includes(date)) return 'Runs late'
  if (signals.early_days.includes(date)) return 'Early start'
  if (signals.heavy_days.includes(date)) return 'Heavy'
  return null
}

/**
 * The days ahead as booked blocks, 8 AM–10 PM, with the figures the reasoning cites underneath.
 * Shows only that time is booked, never what for.
 */
export function LoadCard({ window, load, signals, calendar, baselines }: {
  window: { start_date: string; end_date: string }
  load: DayLoad[]
  signals: Signals
  calendar: GroupedCalendar
  baselines: Baseline[]
}) {
  const span = LAST_HOUR - FIRST_HOUR
  const blocks = new Map((calendar.days ?? []).map(day => [day.date, day.busy] as const))
  const average = signals.average_busy_minutes
  const known = baselines.filter(item => item.usual !== null)
  return <article className="panel rx-card" aria-labelledby="px-ahead">
    <div className="section-heading">
      <h2 id="px-ahead"><span className="rx-step">1</span> The days ahead</h2>
      <p className="muted small">
        {formatDate(window.start_date)} – {formatDate(offsetDate(window.end_date, -1))}
        {average !== null && ` · ${formatMinutes(average)} booked on an average day`}
      </p>
    </div>
    {load.length === 0
      ? <p className="warning small">Your calendar couldn’t be read, so there is nothing to look ahead over.</p>
      : <>
          <div className="rx-cal" style={{ gridTemplateColumns: `repeat(${load.length}, minmax(0, 1fr))` }}>
            {load.map(day => {
              const label = tag(day.date, signals)
              const booked = day.busy_minutes ? `${formatMinutes(day.busy_minutes)} booked` : 'nothing booked'
              return <div key={day.date} className="rx-cal-day">
                <div className="rx-cal-col" role="img"
                  aria-label={`${day.weekday}: ${booked}, ${formatMinutes(day.open_minutes)} open${label ? `, ${label.toLowerCase()}` : ''}`}>
                  {(blocks.get(day.date) ?? []).map(block => {
                    const start = Math.max(FIRST_HOUR, localHours(block.start))
                    const end = Math.min(LAST_HOUR, block.end.slice(0, 10) > day.date ? 24 : localHours(block.end))
                    if (end <= start) return null
                    return <span key={block.start} className="rx-cal-block"
                      style={{ top: `${(start - FIRST_HOUR) / span * 100}%`, height: `${(end - start) / span * 100}%` }} />
                  })}
                </div>
                <span className={label ? 'rx-cal-label rx-busy' : 'rx-cal-label'}>
                  {formatDate(day.date, { weekday: 'short' })}
                </span>
              </div>
            })}
          </div>
          {known.length > 0 && <p className="muted small">
            Measured against your usual {known.map(item =>
              `${item.unit === 'minutes' ? formatMinutes(item.usual as number) : (item.usual as number).toLocaleString()} ${LABELS[item.metric]}`
            ).join(' and ')}.
          </p>}
          <p className="muted small">
            Shaded = booked, 8 AM–10 PM. Open time is what’s left between 8 AM and 8 PM, so it says
            how much room there is to add something — not that you are free. WellAhead sees busy
            times only, not what they are.
          </p>
        </>}
  </article>
}
