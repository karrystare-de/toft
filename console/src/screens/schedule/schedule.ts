// What a week and a month show, and where: which hours, which column of a day, which line. All of it is
// worked out of the days and times that the server says.
import { daysTo, monday, monthDay, plus, shortDay, wholeDay } from '../../days'
import { labelOf, notActive } from '../../levels'
import { visible } from '../../text'
import { isPersonals, type Task, titleOf } from '../tasks/tasks'
import type { Entry, Kind, Slot } from './shapes'

export const NAMES: Record<Kind, string> = { meeting: 'meeting', time_block: 'time block', deadline: 'deadline' }
export const MEANS: Record<Kind, string> = {
  meeting: 'with other people', time_block: 'time kept for something', deadline: 'a day or a moment, with no length',
}
/** What there is to say of one that takes no time, though it lasts. A deadline never takes any. */
export const noTime = ({ kind, free }: Pick<Entry, 'kind' | 'free'>): string | null => (free && kind !== 'deadline' ? 'takes no time' : null)
export const DAY = 1440 // minutes
export const STEP = 15 // minutes that a key moves an entry by
const LOW = 25 // minutes: what is shorter is drawn as high as this, for its title

export const minutesOf = (time: string): number => Number(time.slice(0, 2)) * 60 + Number(time.slice(3))
const two = (n: number) => String(n).padStart(2, '0')
/** `14:30`; a day's end is `24:00`. */
export const timeOf = (minutes: number): string => `${two(Math.floor(minutes / 60))}:${two(minutes % 60)}`
/** `45 min`, `1 h 30`, as the server reads a length. */
export const lengthOf = (minutes: number): string => {
  const [hours, rest] = [Math.floor(minutes / 60), minutes % 60]
  return hours ? `${hours} h${rest ? ` ${two(rest)}` : ''}` : `${rest} min`
}

/** Where an entry is moved to: `at` as `14:30`, `minutes` how long it lasts. */
export interface Place { day: string; at: string | null; minutes: number | null }

/** What one day of an entry is known by, among all that show: a day of a series by its date in it, as its
 * hour may be another one after a change. */
export const keyOf = ({ id, on, series }: Pick<Entry, 'id' | 'on' | 'series'>): string => (series ? `${id} ${on.slice(0, 10)}` : id)
/** Why nothing of an entry can be changed at `level`. */
export function fixedAt(level: string, one: { id: string; read_only: boolean }): string | null {
  const name = visible(labelOf(level))
  if (isPersonals(one)) return `Personal’s is read-only in ${name}: open it in Personal`
  return notActive(level) ?? (one.read_only ? `${name} takes no changes now` : null)
}

/** `14:30–15:15`; `22:00–07:00 on Sun 28 Mar`. */
export function hoursOf({ at, until, day, last_day: last }: Pick<Entry, 'at' | 'until' | 'day' | 'last_day'>, today: string): string {
  if (at === null) return 'all day'
  if (until === null) return at
  const ends = until === '00:00' ? '24:00' : until
  return `${at}–${ends}${last === day ? '' : ` on ${shortDay(last, today)}`}`
}
/** An entry in words, for who can't see where it stands. */
export function saidOf(one: Entry, today: string, how: readonly (string | null)[] = []): string {
  const whole = one.all_day && one.last_day !== one.day ? `${shortDay(one.day, today)} to ${shortDay(one.last_day, today)}` : `${shortDay(one.day, today)} ${hoursOf(one, today)}`
  return [titleOf(one), NAMES[one.kind], whole, noTime(one), one.repeats, one.changed ? 'this day was changed by itself' : null, isPersonals(one) ? 'Personal’s, read-only' : null, ...how].filter(Boolean).join(', ')
}

// -- a day of the week: which hours, and side by side what is on at once

export interface Part {
  one: Entry
  /** The minutes of the day it takes on the page. */
  from: number
  to: number
  /** It began on a day before, or goes on after this one. */
  more: boolean
  goesOn: boolean
  /** Its column of those that the ones beside it take, and how many it has: those after it that are free. */
  column: number
  wide: number
  columns: number
}
/** What is on at some hour of `day`, each in a column of its own while they overlap. */
export function partsOf(entries: readonly Entry[], day: string): Part[] {
  const parts = entries.filter((one) => one.at !== null && one.day <= day && day <= one.last_day).map((one): Part => {
    const from = one.day === day ? minutesOf(one.at ?? '') : 0
    const ends = one.until === null ? from : one.last_day > day || one.until === '00:00' ? DAY : minutesOf(one.until)
    // where the clocks go back it may end at the time it began at, or before that
    const to = Math.min(DAY, Math.max(ends, ends > from ? 0 : from + (one.minutes ?? 0), from + LOW))
    return { one, from: Math.min(from, DAY - LOW), to, more: one.day < day, goesOn: one.last_day > day, column: 0, wide: 1, columns: 1 }
  }).sort((a, b) => a.from - b.from || b.to - a.to)
  let together: Part[] = []
  let until = 0
  const settle = () => {
    const columns = Math.max(0, ...together.map((part) => part.column)) + 1
    for (const part of together) {
      const beside = together.filter((other) => other.column > part.column && other.from < part.to && part.from < other.to)
      Object.assign(part, { columns, wide: Math.min(columns, ...beside.map((other) => other.column)) - part.column })
    }
    together = []
  }
  for (const part of parts) {
    if (part.from >= until) settle()
    const taken = together.filter((other) => other.to > part.from).map((other) => other.column)
    while (taken.includes(part.column)) part.column += 1
    together.push(part)
    until = Math.max(until, part.to)
  }
  settle()
  return parts
}
/** The hours that a week shows: 08 to 18, and as far before and after as something is on. */
export function hoursShown(parts: readonly Part[]): [first: number, last: number] {
  return [
    Math.floor(Math.min(8 * 60, ...parts.map((part) => part.from)) / 60),
    Math.ceil(Math.max(18 * 60, ...parts.map((part) => part.to)) / 60),
  ]
}

// -- what lasts several days: a bar over those

export interface Bar { one: Entry; first: number; last: number; row: number; more: boolean; goesOn: boolean }
/** The bars of `entries` from `from` on, over the `days` that show, each on a line that it has alone. */
export function barsOf(entries: readonly Entry[], from: string, days = 7): Bar[] {
  const to = plus(from, days - 1)
  const bars = entries.filter((one) => one.day <= to && one.last_day >= from).map((one): Bar => ({
    one, first: Math.max(0, daysTo(from, one.day)), last: Math.min(days - 1, daysTo(from, one.last_day)), row: 0, more: one.day < from, goesOn: one.last_day > to,
  })).sort((a, b) => a.first - b.first || (b.last - b.first) - (a.last - a.first))
  for (const [at, bar] of bars.entries()) {
    const taken = bars.slice(0, at).filter((other) => other.last >= bar.first).map((other) => other.row)
    while (taken.includes(bar.row)) bar.row += 1
  }
  return bars
}

// -- days and weeks

export const weekOf = (day: string): string[] => Array.from({ length: 7 }, (_, at) => plus(monday(day), at))
/** The weeks that hold a month (`2026-12`), each by its Monday. */
export function weeksOf(month: string): string[] {
  const weeks: string[] = []
  for (let day = monday(`${month}-01`); day.slice(0, 7) <= month; day = plus(day, 7)) weeks.push(day)
  return weeks
}
export function monthAfter(month: string, by: number): string {
  const at = Number(month.slice(0, 4)) * 12 + Number(month.slice(5, 7)) - 1 + by
  return `${String(Math.floor(at / 12)).padStart(4, '0')}-${two(at % 12 + 1)}`
}
export const weekNumber = (day: string): string => wholeDay(day).split('week ')[1] ?? ''
/** `21 – 27 Dec 2026`, `28 Dec 2026 – 3 Jan 2027`. */
export function spanOf(first: string): string {
  const last = plus(first, 6)
  const year = last.slice(0, 4)
  if (first.slice(0, 7) === last.slice(0, 7)) return `${Number(first.slice(8))} – ${monthDay(last, last)} ${year}`
  return `${monthDay(first, first)}${first.slice(0, 4) === year ? '' : ` ${first.slice(0, 4)}`} – ${monthDay(last, last)} ${year}`
}

/** The tasks that are due on a day. */
export const dueOn = (tasks: readonly Task[], day: string): Task[] => tasks.filter((task) => task.due === day)
export const several = (of: readonly string[]): string => (of.length < 2 ? of.join('') : `${of.slice(0, -1).join(', ')} and ${of.at(-1)}`)

// -- which days a page shows, by its address

/** What shows: a month, or the week that a day is in. */
export type Shown = { month: string } | { day: string }
/** `2026-12` or `2026-12-24`, as an address has it; null for what is neither. */
export function shownIn(given: string): Shown | null {
  const day = given.length === 7 ? `${given}-01` : given
  if (!/^(19|20|21)\d\d-\d\d-\d\d$/.test(day)) return null
  const at = new Date(`${day}T00:00:00Z`)
  if (Number.isNaN(at.getTime()) || at.toISOString().slice(0, 10) !== day) return null
  return given.length === 7 ? { month: given } : { day }
}

// -- what is on now, and next

/** What is on at `now`, and what begins after it: each is a moment, whatever the clocks do. */
export function nextOf(entries: readonly Entry[], now: string): { on: Entry | null; next: Entry | null } {
  const at = Date.parse(now)
  const timed = entries.filter((one) => one.at !== null)
  return {
    on: timed.filter((one) => Date.parse(one.start) <= at && at < Date.parse(one.end)).at(-1) ?? null,
    next: timed.find((one) => Date.parse(one.start) > at) ?? null,
  }
}

// -- an hour for a task

export interface Start { day: string; at: string }
const HALF = 30 // minutes from one start to the next
/** Where `minutes` fit in what is free: at the beginning of each, and every half hour after it. */
export const startsIn = (free: readonly Slot[], minutes: number): Start[] => free.flatMap((slot) => {
  const room = Math.min(slot.minutes, (minutesOf(slot.until) || DAY) - minutesOf(slot.at)) // a clock that changes in it shows more, or less
  return Array.from({ length: Math.max(0, Math.floor((room - minutes) / HALF) + 1) }, (_, at) => ({ day: slot.day, at: timeOf(minutesOf(slot.at) + at * HALF) }))
})
/** Days that are full one after the other for the same reason, as one line. */
export function fullOf(full: readonly { day: string; why: string }[]): { from: string; to: string; why: string }[] {
  const lines: { from: string; to: string; why: string }[] = []
  for (const { day, why } of full) {
    const last = lines.at(-1)
    if (last?.why === why && plus(last.to, 1) === day) last.to = day
    else lines.push({ from: day, to: day, why })
  }
  return lines
}
