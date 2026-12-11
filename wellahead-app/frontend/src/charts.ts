import { formatReading } from './metrics'
import type { Unit } from './api'
/**
 * Chart maths shared by the dashboard panels.
 *
 * Two rules the dashboard holds to, both of which live here rather than in each panel:
 *
 * - A missing day breaks the line. Joining across a gap would draw a number nobody recorded,
 *   and the dataset deliberately has gaps (a day the tracker went uncharged reads as null, not
 *   zero). `runs` returns one polyline per stretch of consecutive recorded days.
 * - Two measures never share a pair of axes. Each metric gets its own chart with its own
 *   bounds, so steps and sleep can sit above one another without implying a common scale.
 */

export type Point = { x: number; y: number }

export type Series = {
  /** One polyline per run of consecutive recorded days. */
  runs: Point[][]
  /** The breaks between runs, drawn as a faint dashed hop with a hollow marker. */
  gaps: { from: Point; to: Point; mid: Point }[]
  /** Where `usual` sits on the same scale, or null when there isn't one yet. */
  usualY: number | null
}

export type Bounds = { lo: number; hi: number }

/**
 * Bounds that leave the line clear of the frame edges, always including `usual` so the
 * reference line never falls outside the plot.
 */
export function bounds(values: (number | null)[], usual: number | null, minSpan = 0): Bounds {
  const known = values.filter((value): value is number => value !== null)
  if (!known.length) return { lo: 0, hi: 1 }
  const seen = usual === null ? known : [...known, usual]
  let low = Math.min(...seen)
  let high = Math.max(...seen)
  // A floor on the range, so a one-beat wobble doesn't fill the chart like a big swing.
  if (high - low < minSpan) {
    const middle = (high + low) / 2
    low = middle - minSpan / 2
    high = middle + minSpan / 2
  }
  if (high === low) return { lo: low - 1, hi: high + 1 }
  const padding = (high - low) * 0.18
  return { lo: low - padding, hi: high + padding }
}

export function series(
  values: (number | null)[],
  usual: number | null,
  size: { width: number; height: number; pad: number },
  minSpan = 0,
): Series {
  const { lo, hi } = bounds(values, usual, minSpan)
  const span = hi - lo || 1
  const step = values.length > 1 ? (size.width - size.pad * 2) / (values.length - 1) : 0
  const place = (value: number, index: number): Point => ({
    x: size.pad + index * step,
    y: size.height - size.pad - ((value - lo) / span) * (size.height - size.pad * 2),
  })

  const runs: Point[][] = []
  values.forEach((value, index) => {
    if (value === null) {
      if (runs.length && runs[runs.length - 1].length) runs.push([])
      return
    }
    if (!runs.length) runs.push([])
    runs[runs.length - 1].push(place(value, index))
  })

  const drawn = runs.filter(run => run.length > 0)
  const gaps = drawn.slice(0, -1).map((run, index) => {
    const from = run[run.length - 1]
    const to = drawn[index + 1][0]
    return { from, to, mid: { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 } }
  })

  return {
    runs: drawn,
    gaps,
    usualY: usual === null
      ? null
      : size.height - size.pad - ((usual - lo) / span) * (size.height - size.pad * 2),
  }
}

export const path = (points: Point[]) =>
  points.map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' ')

/** Minutes as the dashboard writes them: "7h 30m", "45m". */
export function formatMinutes(minutes: number): string {
  const whole = Math.round(Math.abs(minutes))
  const hours = Math.floor(whole / 60)
  const rest = whole % 60
  return hours ? `${hours}h ${String(rest).padStart(2, '0')}m` : `${rest}m`
}

export const formatMetric = (value: number, unit: Unit) => formatReading(value, unit)
