// Days as `2026-12-24`, which is how the server writes one: no hour and no time zone. Today is the
// reader's own (`midnight`).
import { midnight, MONTHS } from './time'

const DAY = 86_400_000 // ms
export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const MONTHS_LONG = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
]
const LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

const at = (day: string): number => Date.parse(`${day}T00:00:00Z`)
const dayOf = (moment: number): string => new Date(moment).toISOString().slice(0, 10)
export const plus = (day: string, days: number): string => dayOf(at(day) + days * DAY)
/** How many days after `from` the day `to` is. */
export const daysTo = (from: string, to: string): number => Math.round((at(to) - at(from)) / DAY)
/** Monday is 0. */
export const weekday = (day: string): number => (new Date(at(day)).getUTCDay() + 6) % 7
/** The Monday of the week `day` is in. */
export const monday = (day: string): string => plus(day, -weekday(day))

/** `24 Dec`, and its year when that is not today's. */
export function monthDay(day: string, today: string): string {
  const [year = '', month = '', date = ''] = day.split('-')
  return `${Number(date)} ${MONTHS[Number(month) - 1] ?? ''}${year === today.slice(0, 4) ? '' : ` ${year}`}`
}
/** The day of a moment, in the reader's own time. */
export const dayOfMoment = (iso: string | null): string => (iso ? monthDay(midnight(new Date(iso)), midnight()) : '–')

/** `today`, `tomorrow`, `yesterday`, else `Thu 24 Dec`. */
export function near(day: string, today: string): string {
  const away = daysTo(today, day)
  if (away === 0) return 'today'
  if (Math.abs(away) === 1) return away > 0 ? 'tomorrow' : 'yesterday'
  return shortDay(day, today)
}
/** `Thu 24 Dec`, and its year when that is not today's. */
export const shortDay = (day: string, today: string): string => `${WEEKDAYS[weekday(day)]} ${monthDay(day, today)}`
/** `Thu 24`, among others of its month. */
export const stripDay = (day: string): string => `${WEEKDAYS[weekday(day)]} ${Number(day.slice(8))}`
const longMonth = (day: string): string => MONTHS_LONG[Number(day.slice(5, 7)) - 1] ?? ''
/** `Thursday 24 December 2026`. */
export const longDay = (day: string): string =>
  `${LONG[weekday(day)]} ${Number(day.slice(8))} ${longMonth(day)} ${day.slice(0, 4)}`
/** The months of days in order: `December`, `November – December`. */
export const monthsOf = (days: string[]): string => [...new Set(days.map(longMonth))].join(' – ')

/** `Monday 21 Dec, week 52`. */
export const wholeDay = (day: string): string => `${LONG[weekday(day)]} ${monthDay(day, day)}, week ${weekOf(day).week}`
/** The week that `day` is in, by its number and by its name (`2026-W52`): it is of the year its Thursday is in. */
export function weekOf(day: string): { week: number; name: string } {
  const thursday = plus(monday(day), 3)
  const year = thursday.slice(0, 4)
  const week = Math.floor(daysTo(`${year}-01-01`, thursday) / 7) + 1
  return { week, name: `${year}-W${String(week).padStart(2, '0')}` }
}
