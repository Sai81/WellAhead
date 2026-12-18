import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import './charts.css'

export type Tone = 'accent' | 'context' | 'faint'

export type Column = {
  key: string
  value: number | null // null = no record: drawn as an empty ring, never as zero
  tone: Tone
  tip: string // tooltip and screen-reader text for this column
}

export type RefLine = { value: number; label: string; tone: 'ink' | 'muted' }

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node) return
    setWidth(node.clientWidth)
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

/** Round only the end away from the baseline (4px), so bars stay anchored to the axis. */
function barPath(x: number, y: number, w: number, h: number): string {
  const r = Math.min(4, w / 2, h)
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`
}

function niceMax(value: number): number {
  if (value <= 0) return 1
  const rough = value / 4 // aim for about four steps up the axis
  const magnitude = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 2.5, 5, 10].find(s => s * magnitude >= rough)! * magnitude
  return Math.ceil(value / step) * step
}

/**
 * One series of columns on a zero baseline, with optional horizontal reference lines
 * (e.g. "Your usual"). Hover or keyboard focus shows each column's tooltip.
 */
export function ColumnChart({ columns, lines = [], height = 140, xLabels, formatTick, label, compact = false }: {
  columns: Column[]
  lines?: RefLine[]
  height?: number
  xLabels: Record<string, string> // which columns get an x-axis label
  formatTick: (value: number) => string
  label: string
  compact?: boolean // small multiple: no y-axis labels, one top tick
}) {
  const [ref, width] = useWidth()
  const [active, setActive] = useState<number | null>(null)

  const left = compact ? 4 : 44
  const right = 6
  const top = compact ? 4 : 14
  const bottom = Object.keys(xLabels).length ? 20 : 4
  const plotW = Math.max(0, width - left - right)
  const plotH = height - top - bottom
  const max = niceMax(Math.max(...columns.map(c => c.value ?? 0), ...lines.map(l => l.value)))
  const y = (v: number) => top + plotH - (v / max) * plotH
  const band = columns.length ? plotW / columns.length : 0
  const barW = Math.max(2, Math.min(28, band - 2)) // at least a 2px gap between bars
  const ticks = compact ? [max] : [0, max / 2, max]
  const tip = active === null ? null : columns[active]

  return <div ref={ref} className="cx-chart" onMouseLeave={() => setActive(null)}>
    {width > 0 && <svg width={width} height={height} role="group" aria-label={label}>
      {ticks.map(t => <g key={t}>
        <line className="cx-grid" x1={left} x2={width - right} y1={y(t)} y2={y(t)} />
        {!compact && <text className="cx-tick" x={left - 6} y={y(t)} dy="0.32em" textAnchor="end">{formatTick(t)}</text>}
      </g>)}

      {columns.map((c, i) => {
        const cx = left + band * i + band / 2
        return <g key={c.key}>
          {c.value === null
            ? <circle className="cx-missing" cx={cx} cy={y(0) - 4} r={3} />
            : c.value > 0 && <path className={`cx-bar cx-${c.tone}${active === i ? ' cx-hot' : ''}`}
                d={barPath(cx - barW / 2, y(c.value), barW, y(0) - y(c.value))} />}
          {xLabels[c.key] && <text className="cx-tick" x={cx} y={height - 5} textAnchor="middle">{xLabels[c.key]}</text>}
          {/* Hit target: the whole band, taller than the bar, focusable for keyboard users. */}
          <rect className="cx-hit" x={left + band * i} y={top} width={band} height={plotH} tabIndex={0}
            aria-label={c.tip} onMouseEnter={() => setActive(i)} onClick={() => setActive(i)} onFocus={() => setActive(i)} onBlur={() => setActive(null)} />
        </g>
      })}

      {lines.map(line => <g key={line.label} className={`cx-ref cx-ref-${line.tone}`}>
        <line x1={left} x2={width - right} y1={y(line.value)} y2={y(line.value)} />
        <text x={width - right} y={y(line.value) - 5} textAnchor="end">{line.label}</text>
      </g>)}
    </svg>}
    {tip && active !== null && <div className="cx-tip" role="status"
      style={{ '--cx-tip-x': `${Math.min(Math.max(left + band * active + band / 2, 70), width - 70)}px` } as CSSProperties}>
      {tip.tip}
    </div>}
  </div>
}

/** The same numbers as a table, for screen readers and anyone who prefers figures. */
export function NumbersTable({ caption, headers, rows }: {
  caption: string; headers: string[]; rows: (string | number)[][]
}) {
  return <details className="cx-numbers">
    <summary>Show the numbers</summary>
    <div>
    <table>
      <caption className="visually-hidden">{caption}</caption>
      <thead><tr>{headers.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => j === 0
        ? <th key={j} scope="row">{cell}</th>
        : <td key={j}>{cell}</td>)}</tr>)}</tbody>
    </table>
    </div>
  </details>
}
