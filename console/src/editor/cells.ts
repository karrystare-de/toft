// What helps to write a table: Tab goes from cell to cell, and rows and columns come and go. Only what
// was asked for is written, in the table that the cursor is in: no other cell is laid out again.
import { isolateHistory } from '@codemirror/commands'
import type { ChangeSpec, EditorState, Line, TransactionSpec } from '@codemirror/state'
import { type Command, EditorView, keymap } from '@codemirror/view'
import { type Cell, cellsOf, type Table, tableAt } from './tables'

const AWAY = 600_000 // ms after Esc in which Tab leaves the text, unless another key comes first

const startIn = ({ first, starts }: Table, { number }: Line): number => starts[number - first] ?? 0
const cellsIn = (table: Table, line: Line): Cell[] => cellsOf(line.text, startIn(table, line))
/** Where the cursor goes in a cell: behind its words. */
const wordsEnd = (line: Line, { from, to }: Cell): number => {
  const text = line.text.slice(from, to)
  return line.from + from + (text.trim() ? text.trimEnd().length : Math.min(1, text.length))
}
/** The table of the cursor, its line there and which cell of it; null outside of every table. */
function here(state: EditorState): { table: Table; line: Line; at: number } | null {
  const { head } = state.selection.main
  const table = tableAt(state, head)
  if (!table) return null
  const line = state.doc.lineAt(head)
  const at = cellsIn(table, line).findLastIndex(({ start }) => line.from + start < head) // right before a `|` is behind the words of the cell it ends
  return { table, line, at: Math.max(at, 0) }
}
const ruleOf = ({ first }: Table) => first + 1
/** The cell that what is put at `at` is in; null before the first `|` of a row, behind its last, and on the line under the head. */
export function cellAt(state: EditorState, at: number): Cell | null {
  const table = tableAt(state, at)
  const line = state.doc.lineAt(at)
  const column = at - line.from
  if (!table || line.number === ruleOf(table)) return null
  return cellsIn(table, line).find(({ start, to }) => (line.text[start] === '|' ? start < column : start <= column) && column <= to) ?? null
}
/** How many cells a row has: as many as the head. */
const widthOf = ({ doc }: EditorState, table: Table): number => cellsIn(table, doc.line(table.first)).length
/** What a new row stands behind: the signs of a quote, and the space under a list's sign. That sign itself
 * may be on the line of the head, never on the one under it. */
export const leadOf = ({ doc }: EditorState, table: Table): string => {
  const line = doc.line(ruleOf(table))
  return line.text.slice(0, startIn(table, line))
}
/** Whether its rows begin and end with a `|`: the line under its head says so, as no cell of it is empty. */
const edgesOf = ({ doc }: EditorState, table: Table): { opens: boolean; closes: boolean } => {
  const line = doc.line(ruleOf(table))
  return { opens: line.text[startIn(table, line)] === '|', closes: line.text.trimEnd().endsWith('|') }
}
/** A row of `cells`, filled up to `width`. */
export const rowOf = (cells: readonly string[], width = cells.length): string => {
  const all = Array.from({ length: Math.max(width, cells.length) }, (_, at) => cells[at] ?? '')
  return `| ${all.join(' | ')} |`
}

/** What changes a table, and where the cursor is then; null when there is nothing to change. */
export type Edit = (state: EditorState) => { changes: ChangeSpec; cursor?: number } | null
/** As one step to take back. */
export function edited(state: EditorState, edit: Edit): TransactionSpec | null {
  const now = edit(state)
  return now && { changes: now.changes, ...(now.cursor !== undefined && { selection: { anchor: now.cursor } }), scrollIntoView: true, annotations: isolateHistory.of('full'), userEvent: 'input.table' }
}
/** An empty row under or over the cursor's; the first of all stands under the head. */
const row = (under: boolean): Edit => (state) => {
  const now = here(state)
  if (state.readOnly || !now) return null
  const { table, line } = now
  const lead = leadOf(state, table)
  const after = state.doc.line(Math.max(under ? line.number : line.number - 1, ruleOf(table))).to
  return { changes: { from: after, insert: state.toText(`\n${lead}${rowOf([], widthOf(state, table))}`) }, cursor: after + 1 + lead.length + 2 }
}
export const rowBelow = row(true)
export const rowAbove = row(false)

/** An empty column after or before the cursor's: a cell in each row that has one there. A row that ends
 * without a `|` needs none behind its last: what a row has not is empty anyway. A row may have more cells
 * than the head, and those are no column: from there it comes behind the last one. */
const column = (behind: boolean): Edit => (state) => {
  const now = here(state)
  if (state.readOnly || !now) return null
  const { table } = now
  const last = widthOf(state, table) - 1
  const at = Math.min(now.at, last)
  const after = behind || now.at > last
  const changes: { from: number; insert: string }[] = []
  let cursor = 0
  for (let no = table.first; no <= table.last; no += 1) {
    const line = state.doc.line(no)
    const cell = cellsIn(table, line)[at]
    if (!cell) continue
    const isRule = no === ruleOf(table)
    const words = isRule ? '---' : ''
    const isEnd = after && line.text[cell.to] !== '|'
    if (isEnd && !isRule && no !== table.first) continue
    const isStart = !after && line.text[cell.start] !== '|'
    const insert = isEnd ? ` | ${isRule ? words : ' |'}` : isStart ? (isRule ? `${words} | ` : '|  | ') : `| ${words} `
    const from = line.from + (after ? cell.to : isStart ? cell.from : cell.start)
    changes.push({ from, insert })
    if (no === table.first) cursor = from + insert.indexOf('|') + 2
  }
  return changes.length ? { changes, cursor } : null
}
export const columnAfter = column(true)
export const columnBefore = column(false)

/** Take out the cursor's row; its head stays, as there is no table without one. */
export const takeRow: Edit = (state) => {
  const now = here(state)
  if (state.readOnly || !now || now.line.number <= ruleOf(now.table)) return null
  const { from, to } = now.line
  return { changes: { from: from - 1, to } }
}
const canGo = (state: EditorState, { table, at }: { table: Table; at: number }): boolean => {
  const width = widthOf(state, table)
  return width > 1 && at < width
}
/** Take out the cursor's column, unless it is the only one. What is left has the signs at its edges that
 * the table has, but for a single column: that is one only with a `|` on both sides. */
export const takeColumn: Edit = (state) => {
  const now = here(state)
  if (state.readOnly || !now || !canGo(state, now)) return null
  const { table, at } = now
  const { opens, closes } = edgesOf(state, table)
  const isLast = widthOf(state, table) === 2 && !closes
  const changes: ChangeSpec[] = []
  for (let no = table.first; no <= table.last; no += 1) {
    const line = state.doc.line(no)
    const cells = cellsIn(table, line)
    if (isLast) changes.push({ from: line.from + startIn(table, line), to: line.to, insert: rowOf([cells[at ? 0 : 1]?.text ?? '']) })
    const cell = cells[at]
    if (isLast || !cell) continue
    const { text } = line
    let [from, to] = [cell.start, cell.to]
    if (at === 0 && (!opens || text[from] !== '|')) to += /^\| ?/.exec(text.slice(to))?.[0].length ?? 0
    else if (!closes && at === cells.length - 1) [from, to] = [text[from - 1] === ' ' ? from - 1 : from, text.length]
    changes.push({ from: line.from + from, to: line.from + to })
  }
  return { changes }
}
/** Which of these the cursor's place has a use for. */
export function rowsAndColumns(state: EditorState): { row: boolean; column: boolean } | null {
  const now = here(state)
  return now && { row: now.line.number > ruleOf(now.table), column: canGo(state, now) }
}

// -- Tab ----------------------------------------------------------------------------------------

/** What comes behind the table's last cell: the ones that its last row has not, one by one, then an empty row. */
const next: Edit = (state) => {
  const table = here(state)?.table
  if (!table) return null
  const line = state.doc.line(table.last)
  const cells = cellsIn(table, line)
  const last = cells.at(-1)
  if (!last || cells.length >= widthOf(state, table)) return rowBelow(state)
  const isClosed = line.text[last.to] === '|'
  const from = line.from + last.to + (isClosed ? 1 : 0)
  const insert = isClosed ? '  |' : /\s$/.test(line.text) ? '|  |' : ' |  |'
  return { changes: { from, insert }, cursor: from + insert.length - 2 }
}
/** The next cell, or the one before. Behind the last one comes an empty row; before the first, and outside
 * of every table, Tab leaves the text as it leaves every field. */
const step = (by: 1 | -1): Command => (view) => {
  const { state } = view
  const now = here(state)
  if (!now) return false
  const { table, line } = now
  let [no, at] = [line.number, now.at + by]
  for (;;) {
    const cells = no === ruleOf(table) ? [] : cellsIn(table, state.doc.line(no))
    const cell = cells[at]
    if (cell) {
      view.dispatch({ selection: { anchor: wordsEnd(state.doc.line(no), cell) }, scrollIntoView: true, userEvent: 'select' })
      return true
    }
    no += by
    if (no < table.first) return false
    // a key that is held makes no row after row
    if (no > table.last) {
      if (state.readOnly) return false
      const more = repeats.has(view) ? null : edited(state, next)
      if (more) view.dispatch(more)
      return true
    }
    at = by > 0 ? 0 : (no === ruleOf(table) ? 0 : cellsIn(table, state.doc.line(no)).length - 1)
  }
}
const repeats = new WeakSet<EditorView>()
const pressed = EditorView.domEventObservers({
  keydown({ repeat }, view) {
    if (repeat) repeats.add(view)
    else repeats.delete(view)
  },
  blur(_event, view) { view.setTabFocusMode(false) }, // who left and comes back is in the table again
})

export const tabs = [pressed, keymap.of([
  { key: 'Tab', run: step(1), shift: step(-1) },
  {
    key: 'Escape',
    run(view) {
      // CodeMirror lets the next Tab leave for two seconds: that is no time to read or hear of it in
      if (here(view.state)) queueMicrotask(() => { view.setTabFocusMode(AWAY) })
      return false
    },
  },
])]
