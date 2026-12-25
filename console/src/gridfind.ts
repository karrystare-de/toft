// Finding in the rows that came: which cells hold every word that was typed.
import type { GridCell } from './components/DataGrid.vue'

/** A text as it is looked through: any case, no accents, and `đ` as `d`. The one place to change when
 * all of the console finds words the same way (ticket 117). */
export function folded(text: string): string {
  const low = text.toLowerCase()
  return /^[\0-\x7f]*$/.test(low) ? low : low.normalize('NFD').replace(/\p{M}+/gu, '').replace(/đ/g, 'd')
}
export const wordsOf = (typed: string): string[] => folded(typed).split(/\s+/).filter(Boolean)

const kept = new WeakMap<readonly GridCell[], readonly string[]>() // folded once for each row, not for each letter typed
const textsOf = (row: readonly GridCell[]): readonly string[] => {
  const had = kept.get(row)
  if (had) return had
  const texts = row.map((cell) => (cell === null ? '' : folded(typeof cell === 'string' ? cell : cell.cut)))
  kept.set(row, texts)
  return texts
}
const SLICE = 500 // rows that are read at once: some hundredths of a second, of the widest
/** Read `rows` once for all that is looked for in them, a part at a time as the page goes on; `done` once
 * they are. What it gives stops it. */
export function make(rows: readonly (readonly GridCell[])[], done: () => void): () => void {
  let timer = 0
  const go = (from: number): void => {
    for (const row of rows.slice(from, from + SLICE)) textsOf(row)
    timer = from + SLICE < rows.length ? window.setTimeout(go, 0, from + SLICE) : window.setTimeout(done)
  }
  go(0)
  return () => window.clearTimeout(timer)
}
/** Whether a text of `rows` is cut, and so found only as far as it is here. */
export const hasCut = (rows: readonly (readonly GridCell[])[]): boolean => rows.some((row) => row.some((cell) => cell !== null && typeof cell !== 'string'))

/** Whether the text in this column of `row` holds each of `words`, in any order. A null has no text. */
export const isHit = (row: readonly GridCell[], column: number, words: readonly string[]): boolean =>
  words.length > 0 && words.every((word) => textsOf(row)[column]?.includes(word))

/** Each cell that `isHit`, row by row in the `order` they show in (as they came, without one): the
 * place among the rows shown times the number of columns, and the column. */
export function hitsIn(rows: readonly (readonly GridCell[])[], order: Uint32Array | null, columns: number, words: readonly string[]): number[] {
  const hits: number[] = []
  const [first, ...others] = words
  if (first === undefined) return hits
  for (let at = 0; at < rows.length; at += 1) {
    const texts = textsOf(rows[order ? order[at] ?? at : at] ?? [])
    for (let column = 0; column < columns; column += 1) {
      const text = texts[column]
      if (text?.includes(first) && others.every((word) => text.includes(word))) hits.push(at * columns + column)
    }
  }
  return hits
}
