import { formatDate } from '../api'
import { formatMinutes, localHours } from './format'
import { CalendarInsights } from './charts/CalendarInsights'
import type { Comparison, GroupedCalendar } from './types'

const FIRST_HOUR = 8
const LAST_HOUR = 22

/** Busy blocks for each past day, 8 AM–10 PM. Shows only that time was booked, not what for. */
export function CalendarStrip({ calendar, comparisons = [] }: { calendar: GroupedCalendar; comparisons?: Comparison[] }) {
  const span = LAST_HOUR - FIRST_HOUR
  return <article className="panel rx-card" aria-labelledby="rx-calendar">
    <div className="section-heading">
      <h2 id="rx-calendar"><span className="rx-step">2</span> Your calendar, same days</h2>
    </div>
    {calendar.days === null
      ? <p className="warning small">Calendar unavailable ({calendar.error_code}). Questions are based on your wearable data only.</p>
      : <>
          <div className="rx-cal" style={{ gridTemplateColumns: `repeat(${calendar.days.length}, minmax(0, 1fr))` }}>
            {calendar.days.map(day => <div key={day.date} className="rx-cal-day">
              <div className="rx-cal-col" role="img"
                aria-label={`${formatDate(day.date, { weekday: 'long' })}: ${day.busy_minutes ? formatMinutes(day.busy_minutes) + ' busy' : 'no busy time'}`}>
                {day.busy.map(block => {
                  const start = Math.max(FIRST_HOUR, localHours(block.start))
                  const end = Math.min(LAST_HOUR, block.end.slice(0, 10) > day.date ? 24 : localHours(block.end))
                  if (end <= start) return null
                  return <span key={block.start} className="rx-cal-block"
                    style={{ top: `${(start - FIRST_HOUR) / span * 100}%`, height: `${(end - start) / span * 100}%` }} />
                })}
              </div>
              <span className={day.busy_minutes >= 240 ? 'rx-cal-label rx-busy' : 'rx-cal-label'}>
                {formatDate(day.date, { weekday: 'short' })}
              </span>
            </div>)}
          </div>
          <p className="muted small">Shaded = busy, 8 AM–10 PM. WellAhead sees busy times only, not what they were, so it asks.</p>
          <CalendarInsights days={calendar.days} comparisons={comparisons} />
        </>}
  </article>
}
