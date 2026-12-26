// What helps to write a table: Tab goes from cell to cell, and rows and columns come and go. Only what
// was asked for is written, in the table that the cursor is in: no other cell is laid out again.
import { isolateHistory } from '@codemirror/commands'
import type { ChangeSpec, EditorState, Line } from '@codemirror/state'
import { type Command, EditorView, keymap } from '@codemirror/view'
import { type Cell, cellsOf, type Table, tableAt } from './tables'

const AWAY = 600_000 // ms after Esc in which Tab leaves the text, unless another key comes first

const cellsIn = (table: Table, line: Line): Cell[] => cellsOf(line.text, table.inside(line))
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
  const at = cellsIn(table, line).findLastIndex(({ start }) => line.from + start <= head)
  return { table, line, at: Math.max(at, 0) }
}
const ruleOf = ({ first }: Table) => first + 1
/** How many cells a row has: as many as the head. */
const widthOf = ({ doc }: EditorState, table: Table): number => cellsIn(table, doc.line(table.first)).length
/** The signs of a quote that its rows stand behind. */
const quoteOf = ({ doc }: EditorState, table: Table): string => {
  const line = doc.line(ruleOf(table))
  return line.text.slice(0, table.inside(line))
}
/** A row of `cells`, filled up to `width`. */
export const rowOf = (cells: readonly string[], width = cells.length): string => {
  const all = Array.from({ length: Math.max(width, cells.length) }, (_, at) => cells[at] ?? '')
  return `| ${all.join(' | ')} |`
}

const change = (view: EditorView, changes: ChangeSpec, anchor?: number): true => {
  view.dispatch({ changes, ...(anchor !== undefined && { selection: { anchor } }), scrollIntoView: true, annotations: isolateHistory.of('full'), userEvent: 'input.table' })
  return true
}
/** An empty row under or over the cursor's; the first of all stands under the head. */
const row = (under: boolean): Command => (view) => {
  const { state } = view
  const now = here(state)
  if (state.readOnly || !now) return false
  const { table, line } = now
  const quote = quoteOf(state, table)
  const after = state.doc.line(Math.max(under ? line.number : line.number - 1, ruleOf(table))).to
  return change(view, { from: after, insert: state.toText(`\n${quote}${rowOf([], widthOf(state, table))}`) }, after + 1 + quote.length + 2)
}
export const rowBelow = row(true)
export const rowAbove = row(false)

/** An empty column after or before the cursor's: a cell in each row that has one there. */
const column = (after: boolean): Command => (view) => {
  const { state } = view
  const now = here(state)
  if (state.readOnly || !now) return false
  const { table, at } = now
  const changes: { from: number; insert: string }[] = []
  let cursor = 0
  let wrote = 0
  for (let no = table.first; no <= table.last; no += 1) {
    const line = state.doc.line(no)
    const cell = cellsIn(table, line)[at]
    if (!cell) continue // a row that ends before: what it has not is empty anyway
    const words = no === ruleOf(table) ? '---' : ' '
    const [from, insert] = after
      ? [cell.to, line.text[cell.to] === '|' ? `| ${words} ` : `${/\s$/.test(line.text) ? '' : ' '}| ${words} |`]
      : [line.text[cell.start] === '|' ? cell.start : cell.from, line.text[cell.start] === '|' ? `| ${words} ` : `| ${words} | `]
    changes.push({ from: line.from + from, insert })
    if (no === table.first) cursor = line.from + from + insert.indexOf('|') + 2
    wrote += 1
  }
  return wrote > 0 && change(view, changes, cursor)
}
export const columnAfter = column(true)
export const columnBefore = column(false)

/** Take out the cursor's row; its head stays, as there is no table without one. */
export const takeRow: Command = (view) => {
  const { state } = view
  const now = here(state)
  if (state.readOnly || !now || now.line.number <= ruleOf(now.table)) return false
  const { from, to } = now.line
  return change(view, { from: from - 1, to })
}
/** Take out the cursor's column, unless it is the only one. */
export const takeColumn: Command = (view) => {
  const { state } = view
  const now = here(state)
  if (state.readOnly || !now || widthOf(state, now.table) < 2) return false
  const changes: ChangeSpec[] = []
  for (let no = now.table.first; no <= now.table.last; no += 1) {
    const line = state.doc.line(no)
    const cell = cellsIn(now.table, line)[now.at]
    if (!cell) continue
    const isBegun = line.text[cell.start] === '|'
    changes.push({ from: line.from + (isBegun ? cell.start : cell.from), to: line.from + cell.to + (isBegun ? 0 : 1) })
  }
  return change(view, changes)
}
/** Which of these the cursor's place has a use for. */
export function rowsAndColumns(state: EditorState): { row: boolean; column: boolean } | null {
  const now = here(state)
  return now && { row: now.line.number > ruleOf(now.table), column: widthOf(state, now.table) > 1 }
}

// -- Tab ----------------------------------------------------------------------------------------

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
    if (no > table.last) return state.readOnly ? false : repeats.has(view) || rowBelow(view)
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
