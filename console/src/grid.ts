// Which rows and columns of a grid are drawn: those in sight, and a few around them. 5,000 rows
// of 300 columns would be more elements than a browser draws in a second.

export const ROW = 26 // px, as style.css has it
const AROUND = 6 // rows, above and below
const CHAR = 7.3 // px, about, of the grid's letters
const WIDEST = 46 // letters
export const SAMPLE = 100 // rows a column's width is taken from

/** The rows in sight, from the first to the one after the last. */
export function rowsInSight(top: number, height: number, rows: number): [number, number] {
  const first = Math.max(0, Math.floor(top / ROW) - AROUND)
  return [Math.min(first, rows), Math.min(rows, Math.ceil((top + height) / ROW) + AROUND)]
}

/** Where each column starts, and where the last one ends. */
export function startsOf(widths: readonly number[]): number[] {
  const starts = [0]
  for (const width of widths) starts.push((starts.at(-1) ?? 0) + width)
  return starts
}

/** The columns in sight, from the first to the one after the last. */
export function columnsInSight(left: number, width: number, starts: readonly number[]): [number, number] {
  const count = starts.length - 1
  let first = 0
  while (first < count - 1 && (starts[first + 1] ?? 0) <= left) first += 1
  let last = first
  while (last < count && (starts[last] ?? 0) < left + width) last += 1
  return [first, last]
}

/** A column's width, by its name and the texts of its first rows (`SAMPLE`). */
export function widthOf(head: string, texts: readonly string[]): number {
  const longest = Math.max(head.length, 5, ...texts.map((text) => text.length))
  return Math.round(Math.min(longest, WIDEST) * CHAR) + 22
}
