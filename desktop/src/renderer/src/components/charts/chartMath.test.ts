import { describe, expect, it } from 'vitest'
import { computeDonutArcs, computeNormalizedHeights, computePercent } from './chartMath'

describe('chartMath', () => {
  it('computes safe percentages clamped to 0..100', () => {
    expect(computePercent(0, 0)).toBe(0)
    expect(computePercent(-5, 10)).toBe(0)
    expect(computePercent(3, 6)).toBe(50)
    expect(computePercent(15, 10)).toBe(100)
  })

  it('computes donut arcs whose fractions sum to 100%', () => {
    const { arcs, total, circumference } = computeDonutArcs(
      [
        { id: 'cash', label: 'Cash', value: 2500, color: '#22c55e' },
        { id: 'upi', label: 'UPI', value: 5000, color: '#3b82f6' },
        { id: 'card', label: 'Card', value: 2500, color: '#f59e0b' }
      ],
      40
    )
    expect(total).toBe(10000)
    expect(arcs.length).toBe(3)
    const pctSum = arcs.reduce((s, a) => s + a.percent, 0)
    expect(pctSum).toBeCloseTo(100, 6)
    expect(arcs[0].dashoffset).toBeCloseTo(0, 6)
    expect(arcs[1].dashoffset).toBeCloseTo(-0.25 * circumference, 4)
  })

  it('returns empty arcs safely when total is zero', () => {
    const { arcs, total } = computeDonutArcs(
      [{ id: 'a', label: 'A', value: 0, color: '#000' }],
      40
    )
    expect(total).toBe(0)
    expect(arcs).toEqual([])
  })

  it('normalizes column heights safely against max value', () => {
    expect(computeNormalizedHeights([])).toEqual([])
    expect(computeNormalizedHeights([0, 0])).toEqual([0, 0])
    expect(computeNormalizedHeights([2, 4, 1])).toEqual([50, 100, 25])
  })
})
