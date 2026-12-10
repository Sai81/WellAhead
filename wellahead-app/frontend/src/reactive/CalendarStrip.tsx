import { BusyStack } from '../BusyStack'
import { CalendarInsights } from './charts/CalendarInsights'
import type { Comparison, GroupedCalendar } from './types'

/**
 * The same stacked chart as the dashboard's calendar, for the days being checked: booked time
 * by kind of commitment between 8 AM and 8 PM, plus anything booked after 8 PM.
 */
export function CalendarStrip({ calendar, comparisons = [], timeZone }: {
  calendar: GroupedCalendar; comparisons?: Comparison[]; timeZone: string
}) {
  const days = calendar.days
  return <article className="panel rx-card" aria-labelledby="rx-calendar">
    <div className="section-heading">
      <div>
        <h2 id="rx-calendar"><span className="rx-step">2</span> Your calendar, same days</h2>
        <p className="muted small">Booked time each day, by what kind of commitment it is.</p>
      </div>
    </div>
    {days === null
      ? <p className="warning small">Calendar unavailable ({calendar.error_code}). Questions are based on your wearable data only.</p>
      : <>
          <BusyStack busy={days.flatMap(day => day.busy)} from={days[0].date} days={days.length}
            timeZone={timeZone} label="weekday" showEvening />
          <CalendarInsights days={days} comparisons={comparisons} />
        </>}
  </article>
}
