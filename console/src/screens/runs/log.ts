// The stretch of a run's log the page holds: whole parts as the server gave them, each with
// where it starts and ends in bytes. It grows at its end as a job writes, and at its start as
// the reader goes back; when it is long it lets a part go at the other side, so a log of any size
// stays quick and both sides know where to go on from.

export const LOG_MAX = 1_000_000 // characters held, about
const PIECE = 64_000 // what follows a part smaller than this is joined to it

export interface LogPart {
  log: string | null
  start?: number
  end?: number
  size?: number
  live: boolean
  note?: string
  kept_in?: string
}

interface Piece {
  text: string
  start: number
  end: number
}
export type Held = readonly Piece[]

const piece = (part: LogPart): Piece => {
  const start = part.start ?? 0
  return { text: part.log ?? '', start, end: part.end ?? start }
}
const long = (held: Held) => held.reduce((n, p) => n + p.text.length, 0) > LOG_MAX

export const startOf = (part: LogPart): Held => [piece(part)]
export const textOf = (held: Held): string => held.map((p) => p.text).join('')
export const startsAt = (held: Held): number => held[0]?.start ?? 0
export const endsAt = (held: Held): number => held.at(-1)?.end ?? 0

/** `held` with what was written after it; the start goes when it is long. */
export function appended(held: Held, part: LogPart): Held {
  const next = piece(part)
  if (next.start !== endsAt(held)) return [next] // the log is another one now
  const last = held.at(-1)
  const now =
    last && last.text.length < PIECE
      ? [...held.slice(0, -1), { text: last.text + next.text, start: last.start, end: next.end }]
      : [...held, next]
  while (now.length > 1 && long(now)) now.shift()
  return now
}

/** `held` with the part before it; the end goes when it is long. */
export function earlier(held: Held, part: LogPart): Held {
  const now = [piece(part), ...held]
  while (now.length > 1 && long(now)) now.pop()
  return now
}
