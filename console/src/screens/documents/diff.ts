// The lines of a unified diff, as `docs.diff` gives it, to be shown.
import { visible } from '../../text'

export interface DiffLine {
  sign: '+' | '-' | '@'
  text: string
  /** How it ends, when that is not with a newline alone. */
  end?: 'CR' | 'no newline'
}
/** More lines would keep the browser busy for nothing: nobody reads them. */
export const MOST_LINES = 2000
const LONGEST = 2000 // letters of one

/** The first `MOST_LINES` that changed, each block after the line it is at, and how many more. */
export function diffLines(diff: string): { lines: DiffLine[]; more: number } {
  const lines: DiffLine[] = []
  let more = 0
  for (const line of diff.split('\n').slice(2)) { // after the names of the two
    const last = lines.at(-1)
    if (line.startsWith('\\')) {
      if (last && !more) last.end = 'no newline'
      continue
    }
    const sign = line[0]
    if (sign !== '+' && sign !== '-' && sign !== '@') continue
    if (lines.length >= MOST_LINES) {
      if (sign !== '@') more += 1
      continue
    }
    if (sign === '@') lines.push({ sign, text: `Line ${/\+(\d+)/.exec(line)?.[1] ?? ''}` })
    else {
      const isReturn = line.endsWith('\r')
      const text = isReturn ? line.slice(1, -1) : line.slice(1)
      const shown = visible(text.slice(0, LONGEST)) + (text.length > LONGEST ? `… (${text.length} letters)` : '')
      lines.push({ sign, text: shown, ...(isReturn && { end: 'CR' as const }) })
    }
  }
  return { lines, more }
}
