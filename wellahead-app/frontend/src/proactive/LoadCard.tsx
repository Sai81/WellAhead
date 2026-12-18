import { useState, type CSSProperties } from 'react'
import { formatDate, offsetDate, type BusyCategory } from '../api'
import { formatMinutes, localHours } from '../reactive/format'
import type { BusyBlock, GroupedCalendar } from '../reactive/types'
import type { DayLoad, Signals } from './types'
import { LoadChange } from './LoadChange'

const FIRST_HOUR = 8
const LAST_HOUR = 22


/**
 * The kinds of commitment the strip colours, in a fixed order. Six is the ceiling — past about
 * seven, colours stop being tellable apart — so the backend folds its eleven event kinds into
 * these. The order is the one that passed colour-blind separation on this background.
 */
const CATEGORIES: { id: BusyCategory; name: string }[] = [
  { id: 'classes', name: 'Classes & labs' },
  { id: 'study', name: 'Study' },
  { id: 'exams', name: 'Exams' },
  { id: 'work', name: 'Work & interviews' },
  { id: 'exercise', name: 'Exercise' },
  { id: 'life', name: 'Life & travel' },
]

/** The strongest thing the backend noticed about a day, or nothing if it looks ordinary. */
function tag(date: string, signals: Signals): string | null {
  if (signals.squeezed_days.includes(date)) return 'Little room'
  if (signals.late_days.includes(date)) return 'Runs late'
  if (signals.early_days.includes(date)) return 'Early start'
  if (signals.heavy_days.includes(date)) return 'Heavy'
  return null
}

const clock = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })

const describe = (block: BusyBlock) => {
  const length = formatMinutes((new Date(block.end).getTime() - new Date(block.start).getTime()) / 60000)
  return `${clock(block.start)} – ${clock(block.end)} · ${length}`
}

type Hovered = { day: string; start: string; block: BusyBlock; column: number }

/**
 * The days ahead as booked blocks, 8 AM–10 PM, with the figures the reasoning cites underneath.
 * Blocks are coloured by kind and name themselves on hover where the calendar supplies that;
 * a live calendar supplies neither, and they stay plain with the time alone.
 */
export function LoadCard({ window, load, signals, calendar, timezone }: {
  window: { start_date: string; end_date: string }
  load: DayLoad[]
  signals: Signals
  calendar: GroupedCalendar
  timezone: string
}) {
  const [hovered, setHovered] = useState<Hovered | null>(null)
  const span = LAST_HOUR - FIRST_HOUR
  const blocks = new Map((calendar.days ?? []).map(day => [day.date, day.busy] as const))
  const average = signals.average_busy_minutes
  const days = load.length
  const present = CATEGORIES.filter(category =>
    (calendar.days ?? []).some(day => day.busy.some(block => block.category === category.id)))
  const named = hovered?.block.title
  const scheduled = (calendar.days ?? []).some(day => day.busy.some(block => block.source === 'wellahead'))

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
          {(present.length > 0 || scheduled) && <ul className="rx-cal-legend">
            {present.map(category => <li key={category.id}>
              <span className={`rx-cal-key cat-dot--${category.id}`} aria-hidden="true" />{category.name}
            </li>)}
            {scheduled && <li><span className="rx-cal-key cat-dot--wellahead" aria-hidden="true" />Proposed by WellAhead</li>}
          </ul>}

          <div className="rx-cal-frame">
            {/* The centre of the hovered column. The CSS keeps the card inside the frame from
                there, so the first and last days don't push it off the edge. */}
            {hovered && <div className="rx-cal-tip" role="status"
              style={{ '--tip-x': `${((hovered.column + 0.5) / load.length) * 100}%` } as CSSProperties}>
              <strong>{named ?? 'Booked'}</strong>
              <span>{describe(hovered.block)}</span>
              {hovered.block.source === 'wellahead' && <span className="rx-cal-tip-cat">
                <span className="rx-cal-key cat-dot--wellahead" aria-hidden="true" />Proposed by WellAhead
              </span>}
              {hovered.block.category && <span className="rx-cal-tip-cat">
                <span className={`rx-cal-key cat-dot--${hovered.block.category}`} aria-hidden="true" />
                {CATEGORIES.find(category => category.id === hovered.block.category)?.name}
              </span>}
            </div>}

            <div className={`rx-cal${load.length > 7 ? ' rx-cal--long' : ''}`} style={{ gridTemplateColumns: `repeat(${load.length}, minmax(0, 1fr))` }}>
              {load.map((day, column) => {
                const label = tag(day.date, signals)
                const booked = day.busy_minutes ? `${formatMinutes(day.busy_minutes)} booked` : 'nothing booked'
                const entries = blocks.get(day.date) ?? []
                // Only spell the entries out when the calendar actually named them. Without
                // titles this would read "Booked …; Booked …" and tell a screen reader nothing
                // the minutes above have not already said.
                const described = entries.some(block => block.title)
                  ? entries.map(block => `${block.title ?? 'Booked'}${
                      block.source === 'wellahead' ? ' (scheduled by WellAhead)' : ''} ${describe(block)}`).join('; ')
                  : ''
                return <div key={day.date} className="rx-cal-day">
                  <div className="rx-cal-col" role="img"
                    aria-label={`${day.weekday}: ${booked}, ${formatMinutes(day.open_minutes)} open${
                      label ? `, ${label.toLowerCase()}` : ''}${described ? `. ${described}` : ''}`}>
                    {entries.map(block => {
                      const start = Math.max(FIRST_HOUR, localHours(block.start))
                      const end = Math.min(LAST_HOUR, block.end.slice(0, 10) > day.date ? 24 : localHours(block.end))
                      if (end <= start) return null
                      const on = hovered?.day === day.date && hovered.start === block.start
                      const dim = hovered && !on ? ' is-dim' : ''
                      const kind = block.source === 'wellahead' ? 'wellahead' : block.category
                      return <span key={block.start}
                        className={`rx-cal-block${kind ? ` cat-fill--${kind}` : ''}${on ? ' is-on' : ''}${dim}`}
                        style={{ top: `${(start - FIRST_HOUR) / span * 100}%`, height: `${(end - start) / span * 100}%` }}
                        onMouseEnter={() => setHovered({ day: day.date, start: block.start, block, column })}
                        onClick={() => setHovered({ day: day.date, start: block.start, block, column })}
                        onMouseLeave={() => setHovered(null)} />
                    })}
                  </div>
                  <span className={label ? 'rx-cal-label rx-busy' : 'rx-cal-label'}>
                    <span className="rx-cal-weekday">{formatDate(day.date, { weekday: 'short' })}</span>
                    <span className="rx-cal-date">{formatDate(day.date, { day: 'numeric' })}</span>
                  </span>
                </div>
              })}
            </div>
          </div>

          <p className="muted small">
            <span className="mobile-chart-hint">Tap a block for details. </span>
            Blocks sit where they fall between 8 AM and 10 PM{present.length > 0 ? ', coloured by what kind of commitment they are' : ''}.
            {' '}Open time is what’s left between 8 AM and 8 PM, so it says how much room there is to
            add something — not that you are free.
            {present.length === 0 && ' Your calendar returns busy times only, so blocks are not split by kind here.'}
          </p>

          {/* Closed by default: the strip above is what the reasoning uses, and this is for
              someone who wants to know how the week ahead differs from the one behind. */}
          <details className="rx-insights">
            <summary>How this compares with the {days} days just gone</summary>
            <LoadChange window={window} calendar={calendar} timezone={timezone} />
          </details>
        </>}
  </article>
}
