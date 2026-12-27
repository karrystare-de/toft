// Moments and lengths of time, in the reader's own time zone. Days without an hour are in `days.ts`.
import { ref } from 'vue'

const NONE = '–'
const two = (n: number) => String(n).padStart(2, '0')
export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** A moment as the server writes one, or as the page's own clock has it. */
export type Moment = string | number | Date | null | undefined
function read(moment: Moment): Date | null {
  const at = moment || moment === 0 ? new Date(moment) : null
  return at && !Number.isNaN(at.getTime()) ? at : null
}

const DAY = 86_400_000 // ms
const HALF_A_YEAR = 183 // days: nearer than that, no day of a month is twice
const NEAR: Record<number, string> = { [-1]: 'yesterday', 0: 'today', 1: 'tomorrow' }
/** The day of a moment, to count days with: one is 23 or 25 hours long where the clocks change. */
const dayNumber = (at: Date) => Date.UTC(at.getFullYear(), at.getMonth(), at.getDate()) / DAY

/** The time of day of a moment, in the reader's own time: `09:58`. */
export function clockOf(moment: Moment): string {
  const at = read(moment)
  return at ? `${two(at.getHours())}:${two(at.getMinutes())}` : NONE
}

/** The one form of a moment, in the reader's own time: `today 09:58`, `yesterday 17:52`,
 * `24 Dec 06:30`, and `24 Dec 2025` when it is of another year and half a year away or more: in
 * January the runs of December keep their times. `exact`, as a run's page has it, says the seconds.
 * A page shows it by `TimeOf`, which has the whole moment on hover. */
export function when(moment: Moment, now?: Date, exact = false): string {
  const at = read(moment)
  if (!at) return NONE
  const today = now ?? here()
  const away = dayNumber(at) - dayNumber(today)
  const isFar = at.getFullYear() !== today.getFullYear() && Math.abs(away) >= HALF_A_YEAR
  const day = NEAR[away] ?? `${at.getDate()} ${MONTHS[at.getMonth()]}${isFar ? ` ${at.getFullYear()}` : ''}`
  if (exact) return `${day} ${clockOf(at)}:${two(at.getSeconds())}`
  return isFar ? day : `${day} ${clockOf(at)}`
}

const [OPENS, ENDS] = ['\uE000', '\uE001'] // of no alphabet
const PUT = new RegExp(`${OPENS}([\\dTZ:.+-]+)${ENDS}`)
/** A moment for a sentence that `TimedWords` shows, so that each has its whole moment on hover. */
export function timed(moment: Moment): string {
  const at = read(moment)
  return at ? `${OPENS}${at.toISOString()}${ENDS}` : NONE
}
/** Such a sentence in parts: words, a moment, words, a moment … */
export const momentsIn = (text: string): string[] => text.split(PUT)
/** Such a sentence as a text, where nothing can be shown on hover. */
export const plainly = (text: string, now?: Date): string => momentsIn(text).map((part, at) => (at % 2 ? when(part, now) : part)).join('')

const dayOf = (at: Date) => `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`

const turned = ref(dayOf(new Date()))
const passed = ref(0)
/** Now, for what a page writes of the day it is: when the day turns, that is written again. */
function here(): Date {
  void turned.value
  return new Date()
}
/** Now, for what a page writes of how long something goes on: that is written again every ten seconds. */
function rightNow(): number {
  void passed.value
  return Date.now()
}
/** The one clock of a page, which may stay open over midnight. Returns what ends it. */
export function followClock(): () => void {
  const look = () => { turned.value = dayOf(new Date()); passed.value = Date.now() }
  look()
  const clock = window.setInterval(look, 10_000)
  document.addEventListener('visibilitychange', look) // the clocks of a page in the background are slow
  return () => {
    window.clearInterval(clock)
    document.removeEventListener('visibilitychange', look)
  }
}

/** Today here, as `2026-12-24`; as an operation's `since` takes it, its start. */
export const midnight = (now?: Date): string => dayOf(now ?? here())

/** The whole moment, for a title: `2026-12-24 09:58:07`. */
export function wholeMoment(moment: Moment): string {
  const at = read(moment)
  if (!at) return NONE
  return `${dayOf(at)} ${two(at.getHours())}:${two(at.getMinutes())}:${two(at.getSeconds())}`
}

/** A time in words: `8 minutes`, `50 seconds`. */
export function lasting(seconds: number): string {
  const [n, unit] = seconds < 60 ? [Math.round(seconds), 'second'] : [Math.round(seconds / 60), 'minute']
  return `${n} ${unit}${n === 1 ? '' : 's'}`
}

/** How long something took from `from` to `to` (a moment, or the page's own clock), as run history
 * says it: `7s`, `1m05s`, `2h03m`. */
export function lasted(from: Moment, to: Moment): string {
  const [began, ended] = [read(from), read(to)]
  if (!began || !ended) return NONE
  const s = Math.max(0, Math.floor((ended.getTime() - began.getTime()) / 1000)) // two clocks may differ
  if (s < 60) return `${s}s`
  return s < 3600 ? `${Math.floor(s / 60)}m${two(s % 60)}s` : `${Math.floor(s / 3600)}h${two(Math.floor((s % 3600) / 60))}m`
}

/** How long something goes on that began then: `3h07m`. */
export const soFar = (from: Moment): string => lasted(from, rightNow())
/** What is left until then: `11h59m left`; '' once it is past. */
export function leftUntil(to: Moment): string {
  const min = Math.floor(((read(to)?.getTime() ?? 0) - rightNow()) / 60_000)
  if (min < 1) return min < 0 ? '' : 'under a minute left'
  return `${min < 60 ? '' : `${Math.floor(min / 60)}h`}${min < 60 ? min : two(min % 60)}m left`
}
