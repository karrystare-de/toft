// The small month of the daily log: which days it shows, and what the server is asked for them.
import { daysTo, monday, plus } from '../../days'
import { monthAfter, weeksOf } from '../schedule/schedule'

const FIRST = '1900-01' // no month before it is gone to
export interface Cell { day: string; isOther: boolean }
/** The weeks of `month`, whole ones: the days of its neighbours stand in the first and the last. */
export const cellsOf = (month: string): Cell[][] =>
  weeksOf(month).map((from) => Array.from({ length: 7 }, (_, at) => plus(from, at)).map((day) => ({ day, isOther: day.slice(0, 7) !== month })))

/** What `docs.daily_days` is asked for all the days from `first` to `last`. It gives the days around one,
 * but when that is among the last `count` it gives those that end with today: a day to come has no log. */
export function askedFor(first: string, last: string, today: string): { day: string; count: number } {
  const count = daysTo(first, last) + 1
  const day = plus(last, -Math.floor((count - 1) / 2))
  const ago = daysTo(day, today)
  return { day, count: ago >= 0 && ago < count ? daysTo(first, today) + 1 : count }
}

/** The last month that may have a log: today's, or that of the day that shows. */
export const lastOf = (day: string, today: string): string => (day > today ? day : today).slice(0, 7)
/** The month `by` months from `month`; null where none has a log. */
export function monthFrom(month: string, by: number, last: string): string | null {
  const to = monthAfter(month, by)
  return to < FIRST || to > last ? null : to
}
/** The same day of another month, or its last. */
export function dayIn(month: string, day: string): string {
  const end = plus(`${monthAfter(month, 1)}-01`, -1)
  const same = `${month}-${day.slice(8)}`
  return same > end ? end : same
}

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }
/** The day that a key goes to from `day`, as in any date grid; null when it is none of its keys. */
export function dayBy(key: string, day: string): string | null {
  const step = STEPS[key]
  if (step) return plus(day, step)
  if (key === 'Home') return monday(day)
  if (key === 'End') return plus(monday(day), 6)
  if (key === 'PageUp' || key === 'PageDown') return dayIn(monthAfter(day.slice(0, 7), key === 'PageUp' ? -1 : 1), day)
  return null
}
