import { describe, expect, it } from 'vitest'

import { dayKey, fromLocalInput, shift, toLocalInput, visibleDays } from './dates'

describe('calendar dates', () => {
  it('shows six weeks from the Monday before the first of the month', () => {
    const days = visibleDays('month', new Date(2026, 11, 15))
    expect(days).toHaveLength(42)
    expect(dayKey(days[0])).toBe('2026-11-30')
    expect(days[0].getDay()).toBe(1)
    expect(dayKey(days[41])).toBe('2027-01-10')
  })

  it('shows the week from Monday to Sunday', () => {
    const days = visibleDays('week', new Date(2027, 0, 3))
    expect(days.map(dayKey)).toEqual([
      '2026-12-28',
      '2026-12-29',
      '2026-12-30',
      '2026-12-31',
      '2027-01-01',
      '2027-01-02',
      '2027-01-03',
    ])
  })

  it('moves by month or by week', () => {
    expect(dayKey(shift('month', new Date(2026, 11, 31), 1))).toBe('2027-01-01')
    expect(dayKey(shift('week', new Date(2026, 11, 31), -1))).toBe('2026-12-24')
  })

  it('round-trips a local time through the API form', () => {
    const iso = fromLocalInput('2026-12-30T18:30')
    expect(iso.endsWith('Z')).toBe(true)
    expect(toLocalInput(iso)).toBe('2026-12-30T18:30')
  })
})
