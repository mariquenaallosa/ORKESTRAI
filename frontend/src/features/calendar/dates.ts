export type CalendarView = 'month' | 'week'

/** Midnight of the given day, in local time. */
export function startOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate())
}

export function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)
}

/** The Monday that starts the week of the given day. */
export function startOfWeek(date: Date): Date {
  const day = startOfDay(date)
  return addDays(day, -((day.getDay() + 6) % 7))
}

/** The days a view shows: whole weeks from Monday, six for a month, one for a week. */
export function visibleDays(view: CalendarView, anchor: Date): Date[] {
  const first =
    view === 'week'
      ? startOfWeek(anchor)
      : startOfWeek(new Date(anchor.getFullYear(), anchor.getMonth(), 1))
  return Array.from({ length: view === 'week' ? 7 : 42 }, (_, index) => addDays(first, index))
}

/** Move the anchor one month or one week back (-1) or forward (1). */
export function shift(view: CalendarView, anchor: Date, step: -1 | 1): Date {
  return view === 'week'
    ? addDays(anchor, 7 * step)
    : new Date(anchor.getFullYear(), anchor.getMonth() + step, 1)
}

/** A key for a local calendar day, such as 2026-12-30. */
export function dayKey(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

/** The value a datetime-local input shows for an instant, in local time. */
export function toLocalInput(iso: string): string {
  const date = new Date(iso)
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${dayKey(date)}T${hours}:${minutes}`
}

/** The instant a datetime-local value means, with its time zone, for the API. */
export function fromLocalInput(value: string): string {
  return new Date(value).toISOString()
}
