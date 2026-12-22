const NONE = '–'
const two = (n: number) => String(n).padStart(2, '0')
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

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

const dayOf = (at: Date) => `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`

/** The start of today here, as an operation's `since` takes it. */
export const midnight = (now = new Date()): string => dayOf(now)

/** The whole moment, for a title. */
export function wholeMoment(iso: string | null | undefined): string {
  const at = read(iso)
  if (!at) return NONE
  return `${dayOf(at)} ${two(at.getHours())}:${two(at.getMinutes())}:${two(at.getSeconds())}`
}

/** How long until `iso`. */
export function until(iso: string | null | undefined, now = new Date()): string {
  const at = read(iso)
  if (!at) return NONE
  const m = Math.max(0, Math.floor((at.getTime() - now.getTime()) / 60_000))
  return m < 60 ? `in ${m}m` : `in ${Math.floor(m / 60)}h ${two(m % 60)}m`
}
