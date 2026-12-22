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

/** The whole moment, for a title. */
export function wholeMoment(iso: string | null | undefined): string {
  const at = read(iso)
  if (!at) return NONE
  const day = `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`
  return `${day} ${two(at.getHours())}:${two(at.getMinutes())}:${two(at.getSeconds())}`
}

/** How long ago `iso` was, for something that still runs. */
export function since(iso: string | null | undefined, now = new Date()): string {
  const at = read(iso)
  if (!at) return NONE
  const s = Math.max(0, Math.round((now.getTime() - at.getTime()) / 1000))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m}m ${two(s % 60)}s` : `${Math.floor(m / 60)}h ${two(m % 60)}m`
}

/** How long until `iso`. */
export function until(iso: string | null | undefined, now = new Date()): string {
  const at = read(iso)
  if (!at) return NONE
  const m = Math.max(0, Math.floor((at.getTime() - now.getTime()) / 60_000))
  return m < 60 ? `in ${m}m` : `in ${Math.floor(m / 60)}h ${two(m % 60)}m`
}
