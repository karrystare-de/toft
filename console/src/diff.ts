// The lines of a unified diff, as the server gives it (`toft.core.diff`), to be shown.
import { visible } from './text'

export interface DiffLine {
  /** `@`: the block of lines after it begins here. */
  sign: '+' | '-' | ' ' | '@'
  text: string
  /** Its number in the first text and in the second; null where it is not in it. */
  was: number | null
  now: number | null
  /** How it ends, when that is not with a newline alone. */
  end?: 'CR' | 'no newline'
}
/** More lines would keep the browser busy for nothing: nobody reads them. */
export const MOST_LINES = 2000
const LONGEST = 2000 // letters of one
const HEAD = /^@@ -(\d+)(?:,\d+)? \+(\d+)/

/** The first `MOST_LINES`, each block after the line it is at, and how many more changed. */
export function diffLines(diff: string): { lines: DiffLine[]; more: number } {
  const lines: DiffLine[] = []
  let more = 0
  let [was, now] = [0, 0]
  for (const line of diff.split('\n').slice(2)) { // after the names of the two
    const last = lines.at(-1)
    if (line.startsWith('\\')) {
      if (last && !more) last.end = 'no newline'
      continue
    }
    const sign = line[0]
    if (sign !== '+' && sign !== '-' && sign !== '@' && sign !== ' ') continue
    if (lines.length >= MOST_LINES) {
      if (sign === '+' || sign === '-') more += 1
      continue
    }
    if (sign === '@') {
      const [, before, after] = HEAD.exec(line) ?? []
      ;[was, now] = [Number(before), Number(after)]
      lines.push({ sign, text: `Line ${after ?? ''}`, was: null, now: null })
      continue
    }
    const isReturn = line.endsWith('\r')
    const text = isReturn ? line.slice(1, -1) : line.slice(1)
    const shown = visible(text.slice(0, LONGEST)) + (text.length > LONGEST ? `… (${text.length} letters)` : '')
    lines.push({
      sign, text: shown, was: sign === '+' ? null : was++, now: sign === '-' ? null : now++, ...(isReturn && { end: 'CR' as const }),
    })
  }
  return { lines, more }
}

/** `3 lines added, 1 removed`. */
export function changeSaid(added: number | null, removed: number | null): string {
  if (!added && !removed) return ''
  const lines = (n: number) => `${n} line${n === 1 ? '' : 's'}`
  if (!added) return `${lines(removed ?? 0)} removed`
  return removed ? `${lines(added)} added, ${removed} removed` : `${lines(added)} added`
}
