<script setup lang="ts">
// Rows of data, as they are: a null apart from an empty text, a number to its last digit. One
// cell has the grid's focus: the arrows move it, Ctrl+C copies its whole value, and Enter shows
// one that is cut. Only the cells in sight are drawn (`grid.ts`).
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, useTemplateRef, watch } from 'vue'
import { failureOf } from '../api'
import { columnsInSight, ROW, rowsInSight, SAMPLE, startsOf, widthOf } from '../grid'
import { usePartKeys } from '../keys'
import { attempt, tell, tellFailure } from '../notices'
import { visible } from '../text'
import FormBox from './FormBox.vue'
import KeyButton from './KeyButton.vue'

export interface GridColumn { name: string; type: string; kind: string }
/** A value as text; null for none; a long text cut, with how many characters it has. */
export type GridCell = string | null | { cut: string; size: number }

const props = defineProps<{
  label: string
  columns: readonly GridColumn[]
  rows: readonly (readonly GridCell[])[]
  /** How many rows came before the first one here. */
  before?: number
  /** The whole text of a cell that is cut, by its place among `rows`. */
  whole: (row: number, column: number) => Promise<string>
}>()
const HEAD = 44 // px, as style.css has it
const PAGE = 15 // rows that PgUp and PgDn go
const box = useTemplateRef('box')
const id = useId()

const scrolled = ref({ top: 0, left: 0, height: 460, width: 1200 })
function look(): void {
  const at = box.value
  if (!at) return
  scrolled.value = { top: at.scrollTop, left: at.scrollLeft, height: at.clientHeight || 460, width: at.clientWidth || 1200 }
}
let resized: ResizeObserver | undefined
onMounted(() => {
  look()
  if (!box.value || typeof ResizeObserver === 'undefined') return
  resized = new ResizeObserver(look)
  resized.observe(box.value)
})
onBeforeUnmount(() => resized?.disconnect())

const said = (cell: GridCell | undefined): string => {
  if (cell === null || cell === undefined) return 'null'
  if (cell === '') return "''"
  return typeof cell === 'string' ? visible(cell).replace(/\n/g, ' ⏎ ') : `${visible(cell.cut).replace(/\n/g, ' ⏎ ')}…`
}
// by the first rows that came, and kept: a column that moves under the reader's eye is no help
const widths = ref<number[]>([])
watch([() => props.columns, () => props.rows.length > 0], () => {
  const first = props.rows.slice(0, SAMPLE)
  widths.value = props.columns.map((column, at) =>
    widthOf(visible(column.name).length > column.type.length ? visible(column.name) : column.type, first.map((row) => said(row[at]))))
}, { immediate: true })
const numbers = computed(() => Math.max(34, String((props.before ?? 0) + props.rows.length).length * 8 + 16)) // px
const starts = computed(() => startsOf(widths.value))
const wide = computed(() => (starts.value.at(-1) ?? 0) + numbers.value)
const columnsShown = computed(() => {
  const [from, to] = columnsInSight(scrolled.value.left, scrolled.value.width, starts.value)
  return props.columns.slice(from, to).map((column, at) => ({ ...column, at: from + at }))
})
const rowsShown = computed(() => {
  const [from, to] = rowsInSight(scrolled.value.top, scrolled.value.height, props.rows.length)
  return props.rows.slice(from, to).map((cells, at) => ({ cells, at: from + at }))
})
const left = (column: number) => `${numbers.value + (starts.value[column] ?? 0)}px`
const width = (column: number) => `${widths.value[column] ?? 0}px`

/** The cell with the focus. It stays on its row, and the row where it is in sight, when rows before
 * it go. */
const at = ref({ row: 0, column: 0 })
watch(() => props.before ?? 0, async (now, was) => {
  const top = Math.max(0, scrolled.value.top - (now - was) * ROW)
  at.value = { ...at.value, row: Math.max(0, at.value.row - (now - was)) }
  scrolled.value = { ...scrolled.value, top }
  await nextTick()
  if (box.value) box.value.scrollTop = top
})
watch(() => props.rows.length, (now) => { at.value = { ...at.value, row: Math.min(at.value.row, Math.max(0, now - 1)) } })
const cellId = (row: number, column: number) => `${id}-${row}-${column}`
const drawn = computed(() =>
  rowsShown.value.some((row) => row.at === at.value.row) && columnsShown.value.some((column) => column.at === at.value.column))

async function go(row: number, column: number): Promise<void> {
  const place = {
    row: Math.min(Math.max(0, row), Math.max(0, props.rows.length - 1)),
    column: Math.min(Math.max(0, column), Math.max(0, props.columns.length - 1)),
  }
  at.value = place
  const view = box.value
  if (!view) return
  const [top, start] = [place.row * ROW, starts.value[place.column] ?? 0]
  const end = start + (widths.value[place.column] ?? 0)
  const [high, long] = [scrolled.value.height - HEAD - ROW, scrolled.value.width - numbers.value]
  if (top < view.scrollTop) view.scrollTop = top
  else if (top > view.scrollTop + high) view.scrollTop = top - high
  if (start < view.scrollLeft) view.scrollLeft = start
  else if (end > view.scrollLeft + long) view.scrollLeft = Math.min(start, end - long)
  look()
  await nextTick()
}
function moved(event: KeyboardEvent): void {
  const { row, column } = at.value
  const [end, last] = [props.columns.length - 1, props.rows.length - 1]
  if (event.altKey || event.metaKey) return
  const to: Record<string, [number, number]> = event.ctrlKey
    ? { Home: [0, 0], End: [last, end] }
    : {
        ArrowUp: [row - 1, column], ArrowDown: [row + 1, column], ArrowLeft: [row, column - 1], ArrowRight: [row, column + 1],
        Home: [row, 0], End: [row, end], PageUp: [row - PAGE, column], PageDown: [row + PAGE, column],
      }
  const place = to[event.key]
  if (place) {
    event.preventDefault()
    void go(...place)
  } else if (event.key === 'Enter' && !event.ctrlKey) {
    event.preventDefault()
    void open()
  } else if (event.ctrlKey && !event.shiftKey && event.key.toLowerCase() === 'c' && !window.getSelection()?.toString()) {
    event.preventDefault()
    void copy()
  }
}

/** The value of the cell with the focus, all of it; undefined when it could not be had. */
async function value(): Promise<string | null | undefined> {
  const { row, column } = at.value
  const cell = props.rows[row]?.[column]
  if (cell === undefined || cell === null || typeof cell === 'string') return cell
  try {
    return await props.whole(row, column)
  } catch (error) {
    tellFailure(failureOf(error))
    return undefined
  }
}
async function copy(): Promise<void> {
  const text = await value()
  if (text === undefined) return
  if (text === null) tell('A null has no text to copy.')
  else if (await attempt(() => navigator.clipboard.writeText(text))) tell('Copied the whole value.')
}
usePartKeys({
  name: 'In the rows', at: () => box.value, later: 'Tab goes into the rows. F1 there shows their keys.',
  lines: () => [
    ['Move', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], [`${PAGE} rows up, or down`, 'PageUp | PageDown'],
    ['First column, last column', 'Home | End'], ['First row, last row', 'Ctrl+Home | Ctrl+End'],
    ['Copy the whole value', 'Ctrl+C'], ['See the whole value', 'Enter'],
  ],
})
const shown = ref<{ name: string; text: string } | null>(null)
async function open(): Promise<void> {
  const { row, column } = at.value
  const text = await value()
  if (text === undefined || text === null) return
  shown.value = { name: `${visible(props.columns[column]?.name ?? '')}, row ${(props.before ?? 0) + row + 1}`, text }
}
</script>

<template>
  <div
    ref="box" class="grid" role="grid" tabindex="0" :aria-label="label" :aria-rowcount="-1" :aria-colcount="columns.length + 1"
    :aria-activedescendant="rows.length && drawn ? cellId(at.row, at.column) : undefined" @scroll.passive="look" @keydown="moved"
  >
    <div class="grid-all" role="rowgroup" :style="{ width: `${wide}px`, height: `${HEAD + rows.length * ROW}px` }">
      <div class="grid-head" role="row" :aria-rowindex="1" :style="{ width: `${wide}px` }">
        <div class="grid-number" role="columnheader" :aria-colindex="1" :style="{ width: `${numbers}px` }">#</div>
        <div
          v-for="column in columnsShown" :key="column.at" class="grid-cell" role="columnheader" :aria-colindex="column.at + 2"
          :class="`is-${column.kind}`" :style="{ left: left(column.at), width: width(column.at) }" :title="`${visible(column.name)} ${column.type}`"
        >
          <span>{{ visible(column.name) }}</span><span class="grid-type">{{ column.type }}</span>
        </div>
      </div>
      <div v-for="row in rowsShown" :key="(before ?? 0) + row.at" class="grid-row" role="row" :aria-rowindex="(before ?? 0) + row.at + 2" :style="{ top: `${HEAD + row.at * ROW}px`, width: `${wide}px` }">
        <div class="grid-number" role="rowheader" :aria-colindex="1" :style="{ width: `${numbers}px` }">{{ (before ?? 0) + row.at + 1 }}</div>
        <div
          v-for="column in columnsShown" :id="cellId(row.at, column.at)" :key="column.at" class="grid-cell" role="gridcell"
          :aria-colindex="column.at + 2" :aria-selected="row.at === at.row && column.at === at.column"
          :class="[`is-${column.kind}`, { 'is-none': row.cells[column.at] === null, 'is-empty': row.cells[column.at] === '' }]"
          :style="{ left: left(column.at), width: width(column.at) }" @click="go(row.at, column.at)" @dblclick="open"
        >
          {{ said(row.cells[column.at]) }}
        </div>
      </div>
    </div>
  </div>
  <FormBox v-if="shown" :title="shown.name" @cancel="shown = null">
    <pre class="whole" tabindex="0">{{ visible(shown.text) }}</pre>
    <div class="row end">
      <span class="muted small grow">{{ shown.text.length.toLocaleString('en') }} characters</span>
      <KeyButton act="copyText" @press="copy">Copy all of it</KeyButton>
      <KeyButton act="cancel" @press="shown = null">Close</KeyButton>
    </div>
  </FormBox>
</template>
