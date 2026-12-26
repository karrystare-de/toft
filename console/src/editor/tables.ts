// The tables of a text. A row stays a line of the text, laid out as a row of a table: so the cursor, an
// input method and the exact text are as on any other line, and nothing is drawn in its place.
import { syntaxTree } from '@codemirror/language'
import type { EditorState } from '@codemirror/state'
import type { SyntaxNode } from '@lezer/common'

/** Where a cell is in its line: its words with the space around them, and the `|` before it when there
 * is one. The last one has all that the line ends with, also a last `|`. */
export interface Cell {
  /** From the `|` before it, or the start of its words. */
  start: number
  from: number
  to: number
  /** What it holds, without the space around it. */
  text: string
}
/** The cells of a row, as GitHub's Markdown splits it: at each `|` but one that a `\` is before, also in
 * code. `after`: where the row starts in the line (`Table.starts`). */
export function cellsOf(line: string, after = 0): Cell[] {
  const cells: Cell[] = []
  const lead = /^\s*/.exec(line.slice(after))?.[0].length ?? 0
  let start = after
  let from = after + lead
  if (line[from] === '|') from += 1
  else from = after
  const add = (to: number) => { cells.push({ start, from, to, text: line.slice(from, to).trim() }) }
  for (let at = from; at < line.length; at += 1) {
    if (line[at] === '\\') at += 1
    else if (line[at] === '|') {
      add(at)
      start = at
      from = at + 1
    }
  }
  if (line.slice(from).trim() || !cells.length) add(line.length)
  return cells
}

export type Side = 'left' | 'right' | 'center' | ''
export interface Table {
  /** The lines of the text it is on, from 1: its head, the one under it, and its rows. */
  first: number
  last: number
  /** Where each of them starts in its line: behind the signs of the quotes and the lists it stands in. */
  starts: readonly number[]
  sides: readonly Side[]
}
const sideOf = (text: string): Side => (/^:-*:$/.test(text) ? 'center' : text.endsWith(':') ? 'right' : text.startsWith(':') ? 'left' : '')

/** The table that `node`, a `Table` of the tree, is. */
export function tableOf({ doc }: EditorState, node: SyntaxNode): Table {
  const first = doc.lineAt(node.from).number
  const last = doc.lineAt(node.to).number
  const starts: number[] = []
  let at = doc.line(first).from
  let row = node.firstChild
  for (const text of doc.iterLines(first, last + 1)) {
    while (row && (row.from < at || !row.name.startsWith('Table'))) row = row.nextSibling // a quote's sign may stand between them
    starts.push(row && row.from <= at + text.length ? row.from - at : 0)
    at += text.length + 1
  }
  const rule = Math.min(first + 1, last)
  return { first, last, starts, sides: cellsOf(doc.line(rule).text, starts[rule - first]).map(({ text }) => sideOf(text)) }
}
/** The table that what is at `at` stands in; null when there is none, or the text is not read that far. */
export function tableAt(state: EditorState, at: number): Table | null {
  const line = state.doc.lineAt(at)
  for (let node: SyntaxNode | null = syntaxTree(state).resolveInner(line.to, -1); node; node = node.parent) {
    if (node.name === 'Table') return tableOf(state, node)
  }
  return null
}

const WIDEST = 44 // letters: a longer cell goes on in a line of its own
export interface Column {
  /** How wide it is, in letters: as its longest cell. */
  wide: number
  /** Its longest word, so that a table with many columns is wider than the page, and no word is cut. */
  word: number
}
/** Its columns, also by the rows that are not in sight, so that none of them moves as one scrolls. */
export function columnsOf({ doc }: EditorState, { first, last, starts }: Table): Column[] {
  const columns: Column[] = []
  let no = first
  for (const text of doc.iterLines(first, last + 1)) {
    if (no !== first + 1) {
      cellsOf(text, starts[no - first]).forEach((cell, at) => {
        const { wide, word } = columns[at] ?? { wide: 3, word: 3 }
        columns[at] = {
          wide: Math.min(Math.max(wide, cell.text.length), WIDEST),
          word: cell.text.length <= word ? word : cell.text.split(/\s/).reduce((most, one) => Math.max(most, Math.min(one.length, WIDEST)), word),
        }
      })
    }
    no += 1
  }
  return columns
}
