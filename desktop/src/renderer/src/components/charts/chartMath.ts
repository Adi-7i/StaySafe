export interface ChartSegment {
  id: string
  label: string
  value: number
  color: string
  formattedValue?: string
}

/** Clamp ratio to [0, 100] safely without NaN/Infinity. */
export function computePercent(part: number, total: number): number {
  if (!Number.isFinite(part) || !Number.isFinite(total) || total <= 0) return 0
  return Math.max(0, Math.min(100, (part / total) * 100))
}

export interface DonutArc {
  id: string
  label: string
  value: number
  color: string
  formattedValue?: string
  percent: number
  dasharray: string
  dashoffset: number
}

/** Compute SVG stroke-dasharray / stroke-dashoffset segments for a circle of given radius. */
export function computeDonutArcs(
  segments: ChartSegment[],
  radius: number
): { arcs: DonutArc[]; total: number; circumference: number } {
  const circumference = 2 * Math.PI * radius
  const positive = segments.filter((s) => Number.isFinite(s.value) && s.value > 0)
  const total = positive.reduce((sum, s) => sum + s.value, 0)
  if (total <= 0) {
    return { arcs: [], total: 0, circumference }
  }

  let cumulative = 0
  const arcs: DonutArc[] = positive.map((seg) => {
    const fraction = seg.value / total
    const len = fraction * circumference
    const arc: DonutArc = {
      id: seg.id,
      label: seg.label,
      value: seg.value,
      color: seg.color,
      formattedValue: seg.formattedValue,
      percent: fraction * 100,
      dasharray: `${len} ${Math.max(0, circumference - len)}`,
      dashoffset: -cumulative
    }
    cumulative += len
    return arc
  })

  return { arcs, total, circumference }
}

/** Compute normalized vertical column heights (0–100%) relative to the maximum bar. */
export function computeNormalizedHeights(values: number[]): number[] {
  const clean = values.map((v) => (Number.isFinite(v) && v > 0 ? v : 0))
  const max = Math.max(...clean, 0)
  if (max <= 0) return clean.map(() => 0)
  return clean.map((v) => Math.max(0, Math.min(100, (v / max) * 100)))
}
