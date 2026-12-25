// Which cell of a grid has its focus, which ones are picked, and the order its rows show in. A row is
// known by its place among those that are here: it stays picked when it goes elsewhere on the page,
// as the rows are sorted, more of them come or the first ones go.
import { shallowRef, watch } from 'vue'
import type { GridCell, GridColumn } from './components/DataGrid.vue'
import { sorted, type Sorting } from './gridsort'

/** `row`: `HEAD` for a column's name. */
export interface Place { row: number; column: number }
export const HEAD = -1
/** Whole rows, whole columns, or each cell there is; else those between two cells. */
type Whole = 'rows' | 'columns' | 'all' | null
export interface Picked {
  /** 1 for each row that is, by its place. */
  rows: Uint8Array
  many: number
  /** The first column, and the last. */
  from: number; to: number
}
interface Of { rows: readonly (readonly GridCell[])[]; columns: readonly GridColumn[]; before?: number }

/** `moved` is told where the row with the focus showed and where it shows now, and how many rows went
 * from the start, once the rows are others. */
export function usePick(props: Of, moved: (was: number, now: number, went: number) => void) {
  const sorting = shallowRef<Sorting | null>(null)
  /** The place of each row in the order they show in; null while that is how they came. */
  const order = shallowRef<Uint32Array | null>(null)
  let turned: Uint32Array | null = null // where each shows
  const at = shallowRef<Place>({ row: 0, column: 0 })
  let since = at.value // the cell that a wider pick began at
  let whole: Whole = null
  /** More than the one cell with the focus; null when there is no more. */
  const picked = shallowRef<Picked | null>(null)

  const placeAt = (shown: number) => order.value?.[shown] ?? shown
  /** Which row on the page it is, from 0; `HEAD` for that. */
  const shownAt = (row: number) => (row === HEAD ? HEAD : order.value && turned ? turned[row] ?? row : row)

  function arrange(): void {
    const { value: by } = sorting
    const column = by && props.columns[by.column]
    order.value = by && column ? sorted(props.rows, column, by) : null
    turned = order.value && new Uint32Array(order.value.length)
    for (const [shown, row] of order.value?.entries() ?? []) (turned as Uint32Array)[row] = shown
  }
  function pick(): void {
    const { rows: { length }, columns } = props
    const [one, other] = [shownAt(at.value.row), shownAt(since.row)]
    const [first, last] = whole === 'columns' || whole === 'all' ? [0, length - 1] : [Math.max(0, Math.min(one, other)), Math.max(one, other)]
    const every = whole === 'rows' || whole === 'all'
    const [from, to] = every ? [0, columns.length - 1] : [Math.min(at.value.column, since.column), Math.max(at.value.column, since.column)]
    const many = last - first + 1
    if (many < 1 || to < from || (many === 1 && from === to && one !== HEAD)) { picked.value = null; return }
    const rows = new Uint8Array(length)
    for (let shown = first; shown <= last; shown += 1) rows[placeAt(shown)] = 1
    picked.value = { rows, many, from, to }
  }
  /** Give the focus to the cell that shows as the `shown`-th row; `wider`: and pick all from where the
   * pick began. */
  function to(shown: number, column: number, wider = false): void {
    const row = Math.min(Math.max(wider ? 0 : HEAD, shown), props.rows.length - 1)
    at.value = { row: row === HEAD ? HEAD : placeAt(row), column: Math.min(Math.max(0, column), Math.max(0, props.columns.length - 1)) }
    if (wider) {
      if (since.row === HEAD) since = { ...since, row: placeAt(0) }
      pick()
    } else unpick()
  }
  function unpick(): void {
    since = at.value
    whole = null
    picked.value = null
  }
  /** Pick the whole row or column of the cell with the focus, or everything; `wider`: from where the
   * pick began. */
  function all(what: NonNullable<Whole>, wider = false): void {
    if (!wider) since = at.value
    whole = what
    pick()
  }
  /** Pick a column by its name; a second one brings those between them too. */
  function pickColumn(column: number): void {
    const wider = whole === 'columns'
    to(shownAt(at.value.row), column, wider)
    all('columns', wider)
  }
  const isPicked = (row: number, column: number): boolean => {
    const { value: now } = picked
    return now ? now.rows[row] === 1 && column >= now.from && column <= now.to : row === at.value.row && column === at.value.column
  }
  /** What a copy takes: the places of its rows, in the order they show in, and its columns. */
  function taken(): { rows: number[]; from: number; to: number } {
    const { value: now } = picked
    if (!now) return { rows: at.value.row === HEAD || !props.rows.length ? [] : [at.value.row], from: at.value.column, to: at.value.column }
    const rows: number[] = []
    for (let shown = 0; shown < props.rows.length; shown += 1) if (now.rows[placeAt(shown)]) rows.push(placeAt(shown))
    return { rows, from: now.from, to: now.to }
  }
  /** Sort by a column: the smallest first, then the largest, then as they came. */
  function sortBy(column: number): void {
    const { value: now } = sorting
    sorting.value = now?.column !== column ? { column, way: 'up' } : now.way === 'up' ? { column, way: 'down' } : null
    arrange()
  }
  function unsort(): void {
    sorting.value = null
    arrange()
  }
  watch([() => props.before ?? 0, () => props.rows], ([now], [was]) => {
    const [went, showed] = [now - was, shownAt(at.value.row)]
    const still = (place: Place): Place => (place.row === HEAD ? place : { ...place, row: Math.min(Math.max(0, place.row - went), Math.max(0, props.rows.length - 1)) })
    at.value = still(at.value)
    since = still(since)
    if (picked.value && went > 0) {
      const rows = picked.value.rows.slice(went)
      const many = rows.reduce((sum, one) => sum + one, 0)
      if (many) picked.value = { ...picked.value, rows, many }
      else unpick()
    }
    arrange()
    moved(showed, shownAt(at.value.row), went)
  })
  // by what they are: a page may give the same ones in a new list
  watch(() => JSON.stringify(props.columns), () => { at.value = { row: 0, column: 0 }; unpick(); unsort() })
  return { at, picked, sorting, order, placeAt, shownAt, to, all, pickColumn, unpick, isPicked, taken, sortBy, unsort }
}
