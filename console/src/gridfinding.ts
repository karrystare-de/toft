// What a grid's find bar looks for, which of the hits its reader is at, and the line it says of them. What
// is a hit is `gridfind.ts`'s; where the focus is and the order the rows show in are `gridpick.ts`'s.
import { computed, onBeforeUnmount, ref, type Ref, watch } from 'vue'
import type { GridCell, GridColumn } from './components/DataGrid.vue'
import { folded, hasCut, hitsIn, make, wordsOf } from './gridfind'
import type { Place } from './gridpick'
import { visible } from './text'

interface Of { rows: readonly (readonly GridCell[])[]; columns: readonly GridColumn[]; more?: boolean }
interface With {
  at: Readonly<Ref<Place>>
  order: Readonly<Ref<Uint32Array | null>>
  shownAt: (row: number) => number
  /** Gives the focus to the cell in the `shown`-th row that shows. */
  go: (shown: number, column: number) => Promise<void>
  /** The rows it looks in, in words. */
  came: Readonly<Ref<string>>
}
const number = (n: number) => n.toLocaleString('en')

export function useFind(props: Of, { at, order, shownAt, go, came }: With) {
  /** What is looked for; null while nothing is. */
  const wanted = ref<string | null>(null)
  const ready = ref(false) // whether each text was read once for it (`make`)
  let from = 0 // the cell where it began, as `hitsIn` counts them
  let halt: (() => void) | undefined
  onBeforeUnmount(() => halt?.())

  /** The columns whose name `@name` begins; null when cells are looked for. */
  const named = computed(() => {
    const name = wanted.value?.trimStart().startsWith('@') ? folded(wanted.value.trim().slice(1)) : null
    return name === null ? null : props.columns.flatMap((column, place) => (name && folded(column.name).startsWith(name) ? [place] : []))
  })
  const words = computed(() => (wanted.value === null || named.value ? [] : wordsOf(wanted.value)))
  const hits = computed(() => (ready.value && words.value.length ? hitsIn(props.rows, order.value, props.columns.length, words.value) : []))
  const here = () => Math.max(0, shownAt(at.value.row)) * props.columns.length + at.value.column
  /** Which of the hits the cell with the focus is; -1 for none. */
  const which = computed(() => { const now = here(); return hits.value.indexOf(now) })
  const cuts = computed(() => wanted.value !== null && hasCut(props.rows))
  const sayFound = computed(() => {
    const cut = cuts.value ? ' Long texts are looked through only as far as they show.' : ''
    if (named.value) return sayColumn(named.value)
    if (!words.value.length) return `Looks in ${came.value}.${cut}`
    if (!ready.value) return `Looking in ${came.value}…`
    const { length } = hits.value
    if (!length) return `Not in ${came.value}.${props.more ? ' There are more: read on, or ask for it in SQL.' : ''}${cut}`
    return `${which.value < 0 ? `${number(length)} cell${length === 1 ? '' : 's'}` : `${number(which.value + 1)} of ${number(length)}`}, in ${came.value}.${cut}`
  })
  function sayColumn(places: readonly number[]): string {
    const now = places.includes(at.value.column) ? at.value.column : places[0]
    if (now === undefined) return wanted.value?.trim() === '@' ? 'Type a column’s name.' : 'No column’s name begins with that.'
    const others = places.length > 1 ? `, ${number(places.indexOf(now) + 1)} of ${number(places.length)} that begin so` : ''
    return `${visible(props.columns[now]?.name ?? '')} is column ${number(now + 1)} of ${number(props.columns.length)}${others}.`
  }

  const toColumn = (place: number) => go(shownAt(at.value.row), place)
  const toHit = (place: number) => go(Math.floor(place / props.columns.length), place % props.columns.length)
  function begin(): void {
    from = here()
    wanted.value = ''
    halt = make(props.rows, () => { ready.value = true; toFound() })
  }
  function toFound(): void {
    const place = named.value ? named.value[0] : hits.value.find((one) => one >= from) ?? hits.value[0]
    if (place !== undefined) void (named.value ? toColumn : toHit)(place)
  }
  /** To the next one, or the one before; after the last comes the first. */
  function step(by: 1 | -1): void {
    const all = named.value ?? hits.value
    const now = named.value ? at.value.column : here()
    const place = by === 1 ? all.find((one) => one > now) ?? all[0] : all.findLast((one) => one < now) ?? all.at(-1)
    if (place === undefined) return
    void (named.value ? toColumn : toHit)(place)
    from = here()
  }
  function stop(): void {
    halt?.()
    wanted.value = null
    ready.value = false
  }
  watch(wanted, (now) => { if (now) toFound() })
  return { wanted, words, sayFound, begin, step, stop }
}
