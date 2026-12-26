// A text that ran before, put into the box of the Scratch page again: at its end as a statement of its
// own, unless it stands there already.
import type { At, Part } from '../../editor/box'
import { type Statement, statementsOf } from '../../editor/statements'

/** What the box holds with `text` in it, and where the first word of `text` is. */
export function put(box: string, text: string, engine: string): { sql: string; at: number; isNew: boolean } {
  const wordsOf = (sql: string, { from, to }: Statement) => sql.slice(from, to)
  const there = statementsOf(box, engine)
  const its = statementsOf(text, engine)
  const [only] = its
  const same = only && its.length === 1 ? there.find((one) => wordsOf(box, one) === wordsOf(text, only)) : undefined
  if (same) return { sql: box, at: same.from, isNew: false }
  const before = closed(box, there.at(-1))
  const start = before && `${before}\n\n`
  return { sql: `${start}${text}`, at: start.length + (only?.from ?? 0), isNew: true }
}
/** The text with its last statement ended: right behind it, as a `;` in a comment ends nothing. */
function closed(box: string, last: Statement | undefined): string {
  if (!last || /[;/]/.test(box[last.end] ?? '')) return box.trimEnd()
  return `${box.slice(0, last.to)};${box.slice(last.to)}`.trimEnd()
}

/** What `SqlEditor` gives of itself. */
interface Box { focus: () => void; sends: (part: Part) => void; wrong: (at: At) => number | null }
/** Put the cursor of `box`, which holds `sql`, at `at`: as if a word there was refused that has no letter. */
export function place(box: Box, sql: string, at: number): void {
  const from = sql.slice(0, at).replace(/\r\n?/g, '\n').length // the box counts a line's end as one
  box.sends({ from, to: from, picked: false, no: 1, of: 1, many: 1, lines: [1, 1], sql: '', whole: false })
  box.wrong({ line: 1, column: 1, length: 0 })
  box.focus()
}
