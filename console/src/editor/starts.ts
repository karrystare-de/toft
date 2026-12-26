// Where the cursor stands as a text opens: where it was last; in today's log at the end of its Log, to
// write on; and in one that nobody opened yet under its first heading. Nothing is written for that.
import type { Text } from '@codemirror/state'
import { isHeading, partsOf, wordsOf } from './sections'

/** A line of the text, from 1, and how many letters of it are before the cursor. */
export interface Spot { line: number; letter: number }
export interface Start {
  /** Where it was last, when anybody knows. */
  kept: Spot | null
  /** Whether it is today's log. */
  log?: boolean
}

const LOG = 'log'
/** Behind the last thing the Log section says, or under its heading; null without one. */
function endOfLog(doc: Text): number | null {
  let log: { after: number; level: number } | null = null
  let end = doc.length
  let closed = -1 // the end of the last block of code in it: a letter there would open it again
  for (const part of partsOf(doc.iterLines())) {
    if (isHeading(part)) {
      if (log && part.level <= log.level) {
        end = part.at - 1
        break
      }
      if (!log && wordsOf(part.said) === LOG) log = part
    } else if (log) closed = part.to
  }
  if (!log) return null
  if (log.after > end) return Math.min(log.after, doc.length)
  let line = doc.lineAt(end)
  while (line.from > log.after && !line.text.trim()) line = doc.line(line.number - 1)
  if (!line.text.trim()) return log.after
  return line.to === closed && line.to < end ? line.to + 1 : line.to
}
function underFirst(doc: Text): number {
  for (const part of partsOf(doc.iterLines())) if (isHeading(part)) return Math.min(part.after, doc.length)
  return 0
}
/** A text that was changed elsewhere since may have fewer lines, and shorter ones. */
function within(doc: Text, { line, letter }: Spot): number {
  const { from, to } = doc.line(Math.min(Math.max(line, 1), doc.lines))
  return Math.min(from + letter, to)
}

export const startOf = (doc: Text, { kept, log }: Start): number =>
  (log ? endOfLog(doc) : null) ?? (kept ? within(doc, kept) : underFirst(doc))
export function spotAt(doc: Text, at: number): Spot {
  const line = doc.lineAt(at)
  return { line: line.number, letter: at - line.from }
}
