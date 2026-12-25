const NONE = '–'
const two = (n: number) => String(n).padStart(2, '0')
export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function read(iso: string | null | undefined): Date | null {
  const at = iso ? new Date(iso) : null
  return at && !Number.isNaN(at.getTime()) ? at : null
}

/** A moment in the owner's own time: the time for one of today, else its day. */
export function startedAt(iso: string | null | undefined, now = new Date()): string {
  const at = read(iso)
  if (!at) return NONE
  const day = `${at.getDate()} ${MONTHS[at.getMonth()]}`
  if (at.getFullYear() !== now.getFullYear()) return `${day} ${at.getFullYear()}`
  const time = `${two(at.getHours())}:${two(at.getMinutes())}`
  return at.toDateString() === now.toDateString() ? `${time}:${two(at.getSeconds())}` : `${day} ${time}`
}

/** How long ago `iso` was, in its largest unit: `3 min ago`, `5 days ago`. */
export function ago(iso: string | null | undefined, now = new Date()): string {
  const at = read(iso)
  if (!at) return NONE
  const min = Math.floor((now.getTime() - at.getTime()) / 60_000)
  if (min < 1) return 'just now'
  if (min < 60) return `${min} min ago`
  const hours = Math.floor(min / 60)
  if (hours < 24) return `${hours} h ago`
  const days = Math.floor(hours / 24)
  if (days < 60) return `${days} day${days === 1 ? '' : 's'} ago`
  return days < 730 ? `${Math.floor(days / 30)} months ago` : `${Math.floor(days / 365)} years ago`
}

const dayOf = (at: Date) => `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`

/** The start of today here, as an operation's `since` takes it. */
export const midnight = (now = new Date()): string => dayOf(now)

/** The whole moment, for a title. */
export function wholeMoment(iso: string | null | undefined): string {
  const at = read(iso)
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
export function lasted(from: string, to: string | number | null): string {
  const [began, ended] = [read(from), typeof to === 'number' ? new Date(to) : read(to)]
  if (!began || !ended) return NONE
  const s = Math.max(0, Math.floor((ended.getTime() - began.getTime()) / 1000)) // two clocks may differ
  if (s < 60) return `${s}s`
  return s < 3600 ? `${Math.floor(s / 60)}m${two(s % 60)}s` : `${Math.floor(s / 3600)}h${two(Math.floor((s % 3600) / 60))}m`
}

/** How long until `iso`. */
export function until(iso: string | null | undefined, now = new Date()): string {
  const at = read(iso)
  if (!at) return NONE
  const m = Math.max(0, Math.floor((at.getTime() - now.getTime()) / 60_000))
  return m < 60 ? `in ${m}m` : `in ${Math.floor(m / 60)}h ${two(m % 60)}m`
}
