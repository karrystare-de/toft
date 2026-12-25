// The stretch of a run's log the page holds: whole parts as the server gave them, each with
// where it starts and ends in bytes. It grows at its end as a job writes, and at its start as
// the reader goes back; when it is long it lets a part go at the other side, so a log of any size
// stays quick and both sides know where to go on from.

import { folded } from '../../gridfind'
import { marked, type Piece } from '../../marks'
import type { Log } from './shapes'

export const LOG_MAX = 1_000_000 // characters held, about
const PIECE = 64_000 // what follows a part smaller than this is joined to it

export interface Part {
  text: string
  start: number
  end: number
}
export type Held = readonly Part[]

const piece = (part: Log): Part => {
  const start = part.start ?? 0
  return { text: part.log ?? '', start, end: part.end ?? start }
}
const long = (held: Held) => held.reduce((n, p) => n + p.text.length, 0) > LOG_MAX

export const startOf = (part: Log): Held => [piece(part)]
export const textOf = (held: Held): string => held.map((p) => p.text).join('')
export const startsAt = (held: Held): number => held[0]?.start ?? 0
export const endsAt = (held: Held): number => held.at(-1)?.end ?? 0

/** What is around a place in the log: the part before it, and the part that begins there. */
export const around = (before: Log | null, after: Log): Held => (before?.log ? [piece(before), piece(after)] : [piece(after)])

const MARKS = 1000 // of a line that shows them: a letter that is looked for may be in it everywhere
/** The line that begins at a part's start, in pieces with the words marked, and the rest of the part. */
export function litIn(text: string, words: readonly string[]): { line: Piece[]; rest: string } {
  const end = text.search(/[\r\n]/)
  const line = marked(end < 0 ? text : text.slice(0, end), words, folded)
  const more = line.splice(MARKS)
  if (more.length) line.push({ text: more.map((one) => one.text).join(''), hit: false })
  return { line, rest: end < 0 ? '' : text.slice(end) }
}

/** `held` with what was written after it; the start goes when it is long. */
export function appended(held: Held, part: Log): Held {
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
export function earlier(held: Held, part: Log): Held {
  const now = [piece(part), ...held]
  while (now.length > 1 && long(now)) now.pop()
  return now
}
