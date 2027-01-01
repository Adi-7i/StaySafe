import { useState } from 'react'
import {
  computeDonutArcs,
  computeNormalizedHeights,
  computePercent,
  type ChartSegment
} from './chartMath'

export function RadialGaugeChart({
  value,
  max,
  label,
  sublabel,
  size = 132,
  strokeWidth = 12,
  color = 'var(--accent, #2563eb)'
}: {
  value: number
  max: number
  label: string
  sublabel?: string
  size?: number
  strokeWidth?: number
  color?: string
}) {
  const pct = computePercent(value, max)
  const radius = (size - strokeWidth) / 2
  const circumference = 2 * Math.PI * radius
  const dashOffset = circumference * (1 - pct / 100)

  return (
    <div className="flex flex-col items-center justify-center gap-2">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="currentColor"
            strokeWidth={strokeWidth}
            className="text-default/50"
          />
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={color}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={dashOffset}
            className="transition-[stroke-dashoffset] duration-500 ease-out motion-reduce:transition-none"
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="text-2xl font-semibold tracking-tight tabular-nums">
            {Math.round(pct)}%
          </span>
          <span className="text-[11px] font-medium text-muted">{label}</span>
        </div>
      </div>
      {sublabel && <span className="text-xs text-muted tabular-nums">{sublabel}</span>}
    </div>
  )
}

export function SegmentedBarChart({ segments }: { segments: ChartSegment[] }) {
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const total = segments.reduce((s, seg) => s + (seg.value > 0 ? seg.value : 0), 0)

  return (
    <div className="space-y-3">
      <div className="flex h-3.5 w-full gap-1 overflow-hidden rounded-full bg-default/40 p-0.5">
        {total === 0 ? (
          <div className="h-full w-full rounded-full bg-default/60" />
        ) : (
          segments
            .filter((s) => s.value > 0)
            .map((seg) => {
              const pct = computePercent(seg.value, total)
              const dimmed = hoveredId !== null && hoveredId !== seg.id
              return (
                <div
                  key={seg.id}
                  onMouseEnter={() => setHoveredId(seg.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  title={`${seg.label}: ${seg.formattedValue ?? seg.value} (${pct.toFixed(0)}%)`}
                  style={{ width: `${pct}%`, backgroundColor: seg.color }}
                  className={`h-full rounded-full transition-all duration-300 motion-reduce:transition-none ${
                    dimmed ? 'opacity-35' : 'opacity-100'
                  }`}
                />
              )
            })
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs">
        {segments.map((seg) => {
          const pct = computePercent(seg.value, total)
          return (
            <div
              key={seg.id}
              onMouseEnter={() => setHoveredId(seg.id)}
              onMouseLeave={() => setHoveredId(null)}
              className="flex cursor-default items-center gap-1.5"
            >
              <span
                className="h-2.5 w-2.5 shrink-0 rounded-full"
                style={{ backgroundColor: seg.color }}
              />
              <span className="text-muted">{seg.label}</span>
              <span className="font-semibold tabular-nums">{seg.formattedValue ?? seg.value}</span>
              <span className="text-[11px] text-muted tabular-nums">({pct.toFixed(0)}%)</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function DonutBreakdownChart({
  segments,
  centerLabel,
  centerValue,
  size = 172,
  strokeWidth = 18
}: {
  segments: ChartSegment[]
  centerLabel: string
  centerValue: string
  size?: number
  strokeWidth?: number
}) {
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const radius = (size - strokeWidth) / 2
  const { arcs } = computeDonutArcs(segments, radius)
  const activeArc = arcs.find((a) => a.id === hoveredId)

  return (
    <div className="flex flex-col items-center gap-6 sm:flex-row sm:items-center">
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="currentColor"
            strokeWidth={strokeWidth}
            className="text-default/40"
          />
          {arcs.map((arc) => {
            const isActive = hoveredId === arc.id
            const dimmed = hoveredId !== null && !isActive
            return (
              <circle
                key={arc.id}
                cx={size / 2}
                cy={size / 2}
                r={radius}
                fill="none"
                stroke={arc.color}
                strokeWidth={isActive ? strokeWidth + 3 : strokeWidth}
                strokeDasharray={arc.dasharray}
                strokeDashoffset={arc.dashoffset}
                onMouseEnter={() => setHoveredId(arc.id)}
                onMouseLeave={() => setHoveredId(null)}
                className={`cursor-pointer transition-all duration-300 motion-reduce:transition-none ${
                  dimmed ? 'opacity-35' : 'opacity-100'
                }`}
              />
            )
          })}
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center px-4 text-center">
          <span className="text-[11px] font-medium text-muted">
            {activeArc ? activeArc.label : centerLabel}
          </span>
          <span className="mt-0.5 text-lg font-semibold tracking-tight tabular-nums">
            {activeArc ? (activeArc.formattedValue ?? activeArc.value) : centerValue}
          </span>
        </div>
      </div>

      <div className="w-full flex-1 space-y-2.5">
        {segments.map((seg) => {
          const arc = arcs.find((a) => a.id === seg.id)
          const pct = arc?.percent ?? 0
          const isActive = hoveredId === seg.id
          return (
            <div
              key={seg.id}
              onMouseEnter={() => setHoveredId(seg.id)}
              onMouseLeave={() => setHoveredId(null)}
              className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs transition-colors ${
                isActive ? 'border-accent/50 bg-default/40' : 'border-separator'
              }`}
            >
              <div className="flex items-center gap-2">
                <span
                  className="h-2.5 w-2.5 rounded-full"
                  style={{ backgroundColor: seg.color }}
                />
                <span className="font-medium uppercase">{seg.label}</span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-muted tabular-nums">{pct.toFixed(0)}%</span>
                <span className="min-w-[78px] text-right font-semibold tabular-nums">
                  {seg.formattedValue ?? seg.value}
                </span>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function RoundedColumnChart({
  segments,
  height = 150
}: {
  segments: ChartSegment[]
  height?: number
}) {
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const heights = computeNormalizedHeights(segments.map((s) => s.value))

  if (segments.length === 0) {
    return <p className="py-8 text-center text-xs text-muted">No data for this period.</p>
  }

  return (
    <div className="flex items-end justify-around gap-3 pt-4" style={{ height: height + 36 }}>
      {segments.map((seg, idx) => {
        const pct = heights[idx]
        const dimmed = hoveredId !== null && hoveredId !== seg.id
        return (
          <div
            key={seg.id}
            onMouseEnter={() => setHoveredId(seg.id)}
            onMouseLeave={() => setHoveredId(null)}
            className={`flex flex-1 flex-col items-center gap-1.5 transition-opacity duration-200 ${
              dimmed ? 'opacity-45' : 'opacity-100'
            }`}
          >
            <span className="text-xs font-semibold tabular-nums">{seg.formattedValue ?? seg.value}</span>
            <div
              className="relative flex w-full max-w-[44px] items-end overflow-hidden rounded-full bg-default/40 p-1"
              style={{ height }}
            >
              <div
                style={{ height: `${Math.max(pct, seg.value > 0 ? 10 : 0)}%`, backgroundColor: seg.color }}
                className="w-full rounded-full transition-[height] duration-500 ease-out motion-reduce:transition-none"
              />
            </div>
            <span className="truncate text-[11px] font-medium capitalize text-muted">
              {seg.label}
            </span>
          </div>
        )
      })}
    </div>
  )
}

export function ProgressMeterBar({
  value,
  max,
  label,
  rightLabel,
  color = '#16a34a'
}: {
  value: number
  max: number
  label?: string
  rightLabel?: string
  color?: string
}) {
  const pct = computePercent(value, max)
  return (
    <div className="space-y-1.5">
      {(label || rightLabel) && (
        <div className="flex items-center justify-between text-xs">
          <span className="text-muted">{label}</span>
          <span className="font-semibold tabular-nums">{rightLabel ?? `${pct.toFixed(0)}%`}</span>
        </div>
      )}
      <div className="h-2.5 w-full overflow-hidden rounded-full bg-default/50">
        <div
          style={{ width: `${pct}%`, backgroundColor: color }}
          className="h-full rounded-full transition-[width] duration-500 ease-out motion-reduce:transition-none"
        />
      </div>
    </div>
  )
}
