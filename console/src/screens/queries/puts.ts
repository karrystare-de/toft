// A statement that is put into the box of the Scratch page: one that ran before, or one that another
// page has for it (`carried.ts`). It stands there as one of its own, unless it does already.
import type { At, Part } from '../../editor/box'
import { type Statement, statementsOf } from '../../editor/statements'

interface Put {
  /** What the box holds with it. */
  sql: string
  /** Where its first word is. */
  at: number
  /** Where it stands: `there` when it did already. */
  where: 'end' | 'start' | 'there'
}
/** The one statement that `text` is, without what stands around it; null when it is none, or several. */
export function onlyOf(text: string, engine: string): string | null {
  const [only, ...others] = statementsOf(text, engine)
  return only && !others.length ? text.slice(only.from, only.to) : null
}
/** The box with `text` at its end. It stands at its start when nothing at the end would be a statement
 * of its own: a quote or a comment that never ends has all that follows it. */
export function put(box: string, text: string, engine: string): Put {
  const there = statementsOf(box, engine)
  const its = onlyOf(text, engine)
  const isIts = (sql: string) => ({ from, to }: Statement) => sql.slice(from, to) === its
  const same = there.find(isIts(box))
  if (same) return { sql: box, at: same.from, where: 'there' }
  const [first] = statementsOf(text, engine)
  const before = closed(box, there.at(-1))
  const start = before && `${before}\n\n`
  const [sql, at] = [`${start}${text}`, start.length + (first?.from ?? 0)]
  if (its === null || statementsOf(sql, engine).some((one) => one.from === at && isIts(sql)(one))) return { sql, at, where: 'end' }
  return { sql: `${closed(text, first)}\n\n${box}`, at: first?.from ?? 0, where: 'start' }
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
