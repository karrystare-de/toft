// One week over all levels: Personal's entries as its own page has them, and of a tenant's when they
// are and how long they take, which is all that leaves a tenant.
import { shortDay } from '../../days'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import { DAY, hoursOf, lengthOf, minutesOf, noTime, timeOf } from '../schedule/schedule'
import type { Entry, Slot } from '../schedule/shapes'
import { titleOf } from '../tasks/tasks'
import type { Busy } from './shapes'

const MINUTE = 60_000 // ms
const LEAST = 30 // minutes: less than that is not free

export const isMine = (one: Entry): boolean => one.level === 'personal'
export const nameOf = (level: string): string => visible(labelOf(level))
/** What an entry is: its title, and of a tenant's that its owner is busy. */
export const whatOf = (one: Entry): string => (isMine(one) ? titleOf(one) : 'busy')

/** A tenant's, laid out as the schedule's own pages lay out an entry: what is not known of it is empty. */
export const entryOf = (one: Busy, at: number): Entry => ({
  ...one, id: `${one.level} ${at}`, on: one.start, title: '', kind: 'meeting', length: one.minutes === null ? null : lengthOf(one.minutes),
  free: false, repeats: null, series: false, changed: false, clock: null, clock_at: null, notes: [], join: null, document: null, edit: '', read_only: true,
})

/** `Tue 22 Dec 23:00–01:00 on Wed 23 Dec` to who looks at that Wednesday; `10:00–11:00` on its own day. */
export function whenOf(one: Entry, day: string, today: string): string {
  if (one.all_day) return one.day === one.last_day ? 'all day' : `all day, ${shortDay(one.day, today)} to ${shortDay(one.last_day, today)}`
  return `${one.day < day ? `${shortDay(one.day, today)} ` : ''}${hoursOf(one, today)}`
}
/** An entry in words, for a tip and for who can't see where it stands. */
export const tipOf = (one: Entry, today: string): string =>
  [`${nameOf(one.level)}: ${whatOf(one)}`, whenOf(one, one.day, today), ...(one.length && !one.all_day ? [one.length] : []), noTime(one)].filter(Boolean).join(', ')

const begins = (one: Entry): number => Date.parse(one.start)
const ends = (one: Entry): number => Date.parse(one.end)
/** Whether it has hours that another can overlap with. A deadline is a moment, a whole day has no hours,
 * and of some their owner says that they take no time. */
export const takesTime = (one: Entry): boolean => !one.all_day && !one.free && begins(one) < ends(one)

/** Two that are on at once: `one` began first. `minutes`: how long both are. */
export interface Overlap { one: Entry; other: Entry; day: string; at: string; until: string; minutes: number }
/** Every two of the week that begins on `from` which are on at once, those of one level too. */
export function overlapsOf(entries: readonly Entry[], from: string): Overlap[] {
  const timed = entries.filter(takesTime).sort((a, b) => begins(a) - begins(b))
  return timed.flatMap((one, at) => timed.slice(at + 1).filter((other) => begins(other) < ends(one)).map((other): Overlap => {
    const first = ends(one) < ends(other) ? one : other // to end
    const before = other.day < from // both were on as the week began
    return {
      one, other, day: before ? from : other.day, at: before ? '00:00' : other.at ?? '', until: first.until ?? '',
      minutes: (ends(first) - begins(other)) / MINUTE,
    }
  }))
}
/** `Personal and acme`, `two of acme`. */
export const pairOf = ({ one, other }: Overlap): string =>
  (one.level === other.level ? `two of ${nameOf(one.level)}` : `${nameOf(one.level)} and ${nameOf(other.level)}`)
/** What `one` overlaps with: `acme, 30 min; borealis, 1 h`. */
export const withIt = (one: Entry, overlaps: readonly Overlap[]): string => overlaps
  .filter((two) => two.one === one || two.other === one)
  .map((two) => `${nameOf((two.one === one ? two.other : two.one).level)}, ${lengthOf(two.minutes)}`).join('; ')

const isOn = (one: Entry, day: string): boolean => one.day <= day && day <= one.last_day
/** What is on that day, the whole days first. */
export const onDay = (entries: readonly Entry[], day: string): Entry[] =>
  entries.filter((one) => isOn(one, day)).sort((a, b) => Number(b.all_day) - Number(a.all_day) || begins(a) - begins(b))

/** What is left of Personal's free hours of a day once the tenants have taken theirs: `10:00 to 11:30`. */
export function freeOn(day: string, slots: readonly Slot[], entries: readonly Entry[]): string[] {
  const taken = entries.filter((one) => !isMine(one) && isOn(one, day)).map((one): [from: number, to: number] => [
    one.all_day || one.day < day ? 0 : minutesOf(one.at ?? ''),
    one.all_day || one.last_day > day || one.until === '00:00' ? DAY : minutesOf(one.until ?? ''),
  ]).sort(([a], [b]) => a - b)
  return slots.filter((slot) => slot.day === day).flatMap((slot) => {
    const end = minutesOf(slot.until)
    const left: string[] = []
    let at = minutesOf(slot.at)
    for (const [from, to] of [...taken, [end, end] as const]) {
      const until = Math.min(from, end)
      if (until - at >= LEAST) left.push(`${timeOf(at)} to ${timeOf(until)}`)
      at = Math.max(at, to)
    }
    return left
  })
}
