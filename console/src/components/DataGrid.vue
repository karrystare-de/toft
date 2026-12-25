<script setup lang="ts">
// Rows of data, as they are: a null apart from an empty text, a number to its last digit. One cell has
// the grid's focus: the arrows move it, with Shift they pick more (`gridpick.ts`), Ctrl+C copies what is
// picked (`gridcopy.ts`), and Enter shows a value that is cut. Ctrl+F finds in the rows (`gridfind.ts`)
// and a column's name sorts them (`gridsort.ts`): those that came, and nothing is asked anew. Only the
// cells in sight are drawn (`grid.ts`), and what is picked, looked for or copied stays on the page.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, useTemplateRef, watch } from 'vue'
import { failureOf } from '../api'
import { copyTable } from '../copy'
import { focusIfLost } from '../focus'
import { columnsInSight, ROW, rowsInSight, SAMPLE, startsOf, widthOf } from '../grid'
import { CELLS_MAX, clipOf, LETTERS_MAX, notedOf } from '../gridcopy'
import { folded, hasCut, hitsIn, isHit, make, wordsOf } from '../gridfind'
import { HEAD, usePick } from '../gridpick'
import { wayOf } from '../gridsort'
import { usePartKeys } from '../keys'
import { attempt, tell, tellFailure } from '../notices'
import { visible } from '../text'
import FormBox from './FormBox.vue'
import GridFind from './GridFind.vue'
import KeyButton from './KeyButton.vue'
import KeyHint from './KeyHint.vue'

export interface GridColumn { name: string; type: string; kind: string }
interface Cut { cut: string; size: number | null }
/** A value as text; null for none; a long text cut, with how many characters it has if that is known. */
export type GridCell = string | null | Cut

const props = defineProps<{
  label: string
  columns: readonly GridColumn[]
  rows: readonly (readonly GridCell[])[]
  /** How many rows came before the first one here. */
  before?: number
  /** The whole texts of cells that are cut, by their places among `rows`. Without it a cut text is all
   * there is, and is never called whole. */
  whole?: (cells: readonly (readonly [row: number, column: number])[]) => Promise<string[]>
  /** Whether more rows can be asked for. */
  more?: boolean
  /** With buttons over it, for the one grid of its page: `slot` adds to them. */
  tools?: boolean
}>()
const TOP = 44 // px: the names of the columns, as style.css has it
const PAGE = 15 // rows that PgUp and PgDn go
const part = useTemplateRef('part')
const box = useTemplateRef('box')
const id = useId()
const number = (n: number) => n.toLocaleString('en')
const many = (n: number, what: string) => `${number(n)} ${what}${n === 1 ? '' : 's'}`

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
async function scrollTo(top: number): Promise<void> {
  scrolled.value = { ...scrolled.value, top }
  await nextTick()
  if (box.value) box.value.scrollTop = top
}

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
    widthOf(visible(column.name).length > column.type.length + 2 ? visible(column.name) : `${column.type} ↑`, first.map((row) => said(row[at]))))
}, { immediate: true })
const numbers = computed(() => Math.max(34, String((props.before ?? 0) + props.rows.length).length * 8 + 16)) // px
const starts = computed(() => startsOf(widths.value))
const wide = computed(() => (starts.value.at(-1) ?? 0) + numbers.value)

// -- which cells
/** The rows in sight stay where they are when others go; of sorted ones, the row with the focus does,
 * if it is in sight. */
const { at, picked, sorting, order, placeAt, shownAt, to, all, pickColumn, unpick, isPicked, taken, sortBy, unsort } = usePick(props, (was, now, went) => {
  const { top, height } = scrolled.value
  const inSight = was !== HEAD && was * ROW >= top - ROW && was * ROW < top + height - TOP
  const by = !sorting.value ? went : inSight ? was - now : 0
  if (by) void scrollTo(Math.max(0, top - by * ROW))
})
const columnsShown = computed(() => {
  const [from, end] = columnsInSight(scrolled.value.left, scrolled.value.width, starts.value)
  return props.columns.slice(from, end).map((column, place) => ({ ...column, at: from + place }))
})
const rowsShown = computed(() => {
  const [from, end] = rowsInSight(scrolled.value.top, scrolled.value.height, props.rows.length)
  return Array.from({ length: end - from }, (_, place) => { const row = placeAt(from + place); return { cells: props.rows[row] ?? [], row, shown: from + place } })
})
const left = (column: number) => `${numbers.value + (starts.value[column] ?? 0)}px`
const width = (column: number) => `${widths.value[column] ?? 0}px`
const cellId = (row: number, column: number) => `${id}-${row}-${column}`
const drawn = computed(() => columnsShown.value.some((column) => column.at === at.value.column)
  && (at.value.row === HEAD || rowsShown.value.some(({ row }) => row === at.value.row)))

/** Scroll to the cell with the focus. */
function intoSight(): void {
  const view = box.value
  if (!view) return
  const { row, column } = at.value
  const [top, start] = [shownAt(row) * ROW, starts.value[column] ?? 0]
  const end = start + (widths.value[column] ?? 0)
  const [high, long] = [scrolled.value.height - TOP - ROW, scrolled.value.width - numbers.value]
  if (row === HEAD) { /* it is always in sight */ } else if (top < view.scrollTop) view.scrollTop = top
  else if (top > view.scrollTop + high) view.scrollTop = top - high
  if (start < view.scrollLeft) view.scrollLeft = start
  else if (end > view.scrollLeft + long) view.scrollLeft = Math.min(start, end - long)
  look()
}
/** The focus to the cell in the `shown`-th row that shows, or with `wider` all from the one before to it. */
async function go(shown: number, column: number, wider = false): Promise<void> {
  to(shown, column, wider)
  intoSight()
  await nextTick()
}
const toGrid = () => box.value?.focus({ preventScroll: true })
const sayPicked = computed(() => {
  const { value: now } = picked
  if (!now) return at.value.row === HEAD ? `On the name of ${visible(props.columns[at.value.column]?.name ?? '')}: Enter sorts by it.` : props.tools ? 'Shift and the arrows, or Shift and a click, pick more cells.' : ''
  const columns = now.to - now.from + 1
  const every = now.many === props.rows.length && columns === props.columns.length
  return `Picked: ${every ? 'all ' : ''}${many(now.many * columns, 'cell')}, ${many(now.many, 'row')} and ${many(columns, 'column')}.`
})

// -- the order they show in
const came = computed(() => (props.before ? `the ${number(props.rows.length)} rows that are still here` : props.rows.length === 1 ? 'the one row that came' : `the ${number(props.rows.length)} rows that came`))
const saySorted = computed(() => {
  const { value: by } = sorting
  const column = by && props.columns[by.column]
  return column ? `Sorted by ${visible(column.name)}, ${wayOf(column, by.way)}: only ${came.value}${props.more ? ', not the rest' : ''}.` : ''
})
function sort(column: number): void {
  sortBy(column)
  void scrollTo(0)
}
async function asTheyCame(): Promise<void> {
  unsort()
  intoSight()
  await nextTick()
  focusIfLost(box.value)
}

// -- finding
const bar = useTemplateRef('bar')
/** What is looked for; null while nothing is. */
const wanted = ref<string | null>(null)
const ready = ref(false) // whether each text was read once for it (`make`)
let from = 0 // the cell where it began, as `hitsIn` counts them
let stop: (() => void) | undefined
onBeforeUnmount(() => stop?.())
const columnsNamed = computed(() => {
  const name = wanted.value?.trimStart().startsWith('@') ? folded(wanted.value.trim().slice(1)) : null
  return name === null ? null : props.columns.flatMap((column, place) => (name && folded(column.name).startsWith(name) ? [place] : []))
})
const words = computed(() => (wanted.value === null || columnsNamed.value ? [] : wordsOf(wanted.value)))
const hits = computed(() => (ready.value && words.value.length ? hitsIn(props.rows, order.value, props.columns.length, words.value) : []))
const here = () => Math.max(0, shownAt(at.value.row)) * props.columns.length + at.value.column
/** Which of the hits the cell with the focus is; -1 for none. */
const which = computed(() => { const now = here(); return hits.value.indexOf(now) })
const cuts = computed(() => wanted.value !== null && hasCut(props.rows))
const sayFound = computed(() => {
  const { value: named } = columnsNamed
  if (named) {
    const [first] = named
    const now = named.includes(at.value.column) ? at.value.column : first
    if (now === undefined) return wanted.value?.trim() === '@' ? 'Type a column’s name.' : 'No column’s name begins with that.'
    const others = named.length > 1 ? `, ${number(named.indexOf(now) + 1)} of ${number(named.length)} that begin so` : ''
    return `${visible(props.columns[now]?.name ?? '')} is column ${number(now + 1)} of ${number(props.columns.length)}${others}.`
  }
  const cut = cuts.value ? ' Long texts are looked through only as far as they show.' : ''
  if (!words.value.length) return `Looks in ${came.value}.${cut}`
  if (!ready.value) return `Looking in ${came.value}…`
  if (!hits.value.length) return `Not in ${came.value}.${props.more ? ' There are more: read on, or ask for it in SQL.' : ''}${cut}`
  return `${which.value < 0 ? many(hits.value.length, 'cell') : `${number(which.value + 1)} of ${number(hits.value.length)}`}, in ${came.value}.${cut}`
})
async function find(): Promise<void> {
  if (!props.rows.length) return tell('There are no rows to find in.')
  if (wanted.value !== null) return bar.value?.start()
  from = here()
  wanted.value = ''
  stop = make(props.rows, () => { ready.value = true; toFound() })
}
function toFound(): void {
  const { value: named } = columnsNamed
  const place = named ? named[0] : hits.value.find((one) => one >= from) ?? hits.value[0]
  if (place === undefined) return
  void (named ? go(shownAt(at.value.row), place) : go(Math.floor(place / props.columns.length), place % props.columns.length))
}
function step(by: 1 | -1): void {
  const { value: named } = columnsNamed
  const all = named ?? hits.value
  const now = named ? at.value.column : here()
  const place = by === 1 ? all.find((one) => one > now) ?? all[0] : all.findLast((one) => one < now) ?? all.at(-1)
  if (place === undefined) return
  void (named ? go(shownAt(at.value.row), place) : go(Math.floor(place / props.columns.length), place % props.columns.length))
  from = here()
}
function leave(): void {
  stop?.()
  wanted.value = null
  ready.value = false
  toGrid()
}
watch(wanted, (now) => { if (now) toFound() })

// -- the keys
function keyed(event: KeyboardEvent): void {
  if (!event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return
  const run = { f: find, c: bar.value?.has(event.target as Element) && !bar.value.marked() ? copy : undefined }[event.key.toLowerCase()]
  if (!run) return
  event.preventDefault()
  void run()
}
/** What the browser has picked of a text goes: Ctrl+C would copy that. */
const unmark = () => window.getSelection()?.removeAllRanges()
function moved(event: KeyboardEvent): void {
  const { ctrlKey, shiftKey, key } = event
  if (event.altKey || event.metaKey) return
  const [row, { column }] = [shownAt(at.value.row), at.value]
  const [end, last] = [props.columns.length - 1, props.rows.length - 1]
  const places: Record<string, [number, number]> = ctrlKey
    ? { Home: [0, 0], End: [last, end], ArrowUp: [0, column], ArrowDown: [last, column], ArrowLeft: [row, 0], ArrowRight: [row, end] }
    : {
        ArrowUp: [row - 1, column], ArrowDown: [row + 1, column], ArrowLeft: [row, column - 1], ArrowRight: [row, column + 1],
        Home: [row, 0], End: [row, end], PageUp: [row === HEAD ? row : Math.max(0, row - PAGE), column], PageDown: [row + PAGE, column],
      }
  const place = places[key]
  const run = place ? () => go(...place, shiftKey) : pressing()[`${ctrlKey ? 'Ctrl+' : ''}${shiftKey ? 'Shift+' : ''}${key.length === 1 ? key.toUpperCase() : key}`]
  if (!run) return
  event.preventDefault()
  if (key !== 'Enter' && !(ctrlKey && key.toLowerCase() === 'c')) unmark()
  void run()
}
const pressing = (): Record<string, (() => unknown) | undefined> => ({
  'Ctrl+A': () => all('all'), 'Ctrl+ ': () => all('columns'), 'Shift+ ': () => all('rows'),
  Enter: () => (at.value.row === HEAD ? sort(at.value.column) : open()),
  'Ctrl+C': window.getSelection()?.toString() ? undefined : () => copy(),
  Escape: picked.value ? unpick : wanted.value !== null ? leave : undefined,
})
/** A click with Shift picks cells, and none of the page's text. */
function pressed(event: MouseEvent): void {
  if (!event.shiftKey) return
  event.preventDefault()
  unmark()
  toGrid()
}
usePartKeys({
  name: 'In the rows', at: () => part.value,
  later: props.tools ? 'Tab goes into the rows, and there Ctrl+F, Find and Ctrl+C, Copy work. F1 there shows their other keys.' : 'Tab goes into the rows. F1 there shows their keys.',
  lines: () => (bar.value?.has(document.activeElement)
    ? [['Next', 'Enter'], ['Previous', 'Shift+Enter'], ['Close', 'Escape'], ['Copy', 'Ctrl+C'], ['Find', 'Ctrl+F']]
    : [
        ['Move', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], [`${PAGE} rows up, or down`, 'PageUp | PageDown'],
        ['First column, last column', 'Home | End'], ['First row, last row', 'Ctrl+Home | Ctrl+End'],
        ['Pick more cells', 'Shift+ArrowUp | Shift+ArrowDown | Shift+ArrowLeft | Shift+ArrowRight'],
        ['Pick the row, the column', 'Shift+Space | Ctrl+Space'], ['Pick all that came', 'Ctrl+A'], ['Pick one cell again', 'Escape'],
        [`Copy what is picked${props.whole ? ', whole' : ''}`, 'Ctrl+C'], [`See the ${props.whole ? 'whole ' : ''}value; on a column’s name, sort by it`, 'Enter'], ['Find in the rows that came', 'Ctrl+F'],
      ]),
})

// -- whole values
let turn = 0 // of the copies: the last one is on the clipboard
const isCut = (cell: GridCell | undefined): cell is Cut => typeof cell === 'object' && cell !== null
/** Nobody can give the rest of a cut text: what there is of it, so that it shows, and that it is a part. */
const partOf = ({ cut }: Cut) => `${cut}…`
const sayPart = ({ cut, size }: Cut) => `the first ${number(cut.length)}${size === null ? '' : ` of ${number(size)}`} characters: this page has no more of it.`
const COPIED = 'Copied the whole value.'
/** Copy what is picked, each cut text whole if there is who gives it; `named`: under the names of its columns. */
async function copy(named = false): Promise<void> {
  const { rows, from: first, to: end } = taken()
  const count = rows.length * (end - first + 1)
  if (!count) return tell('No cell is picked.')
  const cells = rows.map((row) => (props.rows[row] ?? []).slice(first, end + 1))
  const letters = count > 1 && count <= CELLS_MAX ? cells.flat().reduce((sum: number, cell) => sum + (cell === null ? 0 : typeof cell === 'string' ? cell.length : (props.whole && cell.size) || cell.cut.length), 0) : 0
  if (count > CELLS_MAX || letters > LETTERS_MAX) {
    const [what, most] = count > CELLS_MAX ? [`${number(count)} cells`, CELLS_MAX] : [`${number(letters)} characters`, LETTERS_MAX]
    return tellFailure({ code: 'TOO_MUCH_TO_COPY', message: `${what} are more than one copy takes: ${number(most)} at most`, hint: `Pick fewer${props.tools ? ', or save all rows to a file' : ''}.` })
  }
  if (count === 1 && cells[0]?.[0] === null && !named) return tell('A null has no text to copy.')
  const mine = ++turn
  const cut = cells.flatMap((row, place) => row.flatMap((cell, column) => (isCut(cell) ? [{ place, column, cell }] : [])))
  let texts = cut.map(({ cell }) => partOf(cell))
  if (cut.length && props.whole) {
    if (cut.length > 1) tell(`Asking for the whole of ${many(cut.length, 'long text')}…`)
    try {
      texts = await props.whole(cut.map(({ place, column }) => [rows[place] ?? 0, first + column]))
    } catch (error) {
      const failure = failureOf(error)
      return mine === turn ? tellFailure({ ...failure, message: `nothing was copied: ${failure.message}` }) : undefined
    }
    if (mine !== turn) return
  }
  for (const [place, { place: row, column }] of cut.entries()) (cells[row] as GridCell[])[column] = texts[place] ?? ''
  const columns = props.columns.slice(first, end + 1)
  const names = `with the name${columns.length === 1 ? ' of its column' : `s of ${number(columns.length)} columns`}`
  const [part] = props.whole ? [] : cut
  const alone = count === 1 && !named
  const partly = part && !alone ? `${number(cut.length)} of ${many(count, 'cell')} ${cut.length === 1 ? 'is' : 'are'} cut at ${number(part.cell.cut.length)} characters: this page has no more of ${cut.length === 1 ? 'it' : 'them'}.` : ''
  await put(columns, cells as (string | null)[][], named, !alone ? `Copied ${many(count, 'cell')}${named ? ` ${names}` : ''}, as Excel reads them.` : part ? `Copied ${sayPart(part.cell)}` : COPIED, partly)
}
async function put(columns: readonly GridColumn[], cells: (string | null)[][], named: boolean, done: string, partly = ''): Promise<void> {
  const clip = clipOf(columns, cells, named)
  if (await attempt(() => copyTable(clip.text, clip.html, 'the cells'))) tell(done, { hint: [partly, notedOf(clip)].filter(Boolean).join(' ') || null })
}
/** `part`: what is said of a text that nobody has the rest of. */
const shown = shallowRef<{ column: GridColumn; row: number; text: string; part?: string } | null>(null)
async function open(): Promise<void> {
  const { row, column } = at.value
  const [cell, of] = [props.rows[row]?.[column] ?? null, props.columns[column]]
  if (cell === null || !of) return
  const place = (props.before ?? 0) + row + 1
  if (isCut(cell) && !props.whole) { shown.value = { column: of, row: place, text: partOf(cell), part: sayPart(cell) }; return }
  let text: string | undefined
  try {
    text = isCut(cell) ? (await props.whole?.([[row, column]]))?.[0] : cell
  } catch (error) {
    return tellFailure(failureOf(error))
  }
  shown.value = { column: of, row: place, text: text ?? '' }
}
/** The buttons over the rows take the focus from them: it goes back, and the arrows go on. */
async function then(run: () => Promise<void>): Promise<void> {
  const had = document.activeElement
  if (had instanceof HTMLButtonElement && had.closest('.grid-tools')) toGrid()
  await run()
}
</script>

<template>
  <div v-if="tools" class="row grid-tools">
    <span class="small grow" role="status">{{ sayPicked }}</span>
    <KeyButton alike small @press="find">Find <KeyHint keys="Ctrl+F" /></KeyButton>
    <KeyButton alike small @press="then(copy)">Copy <KeyHint keys="Ctrl+C" /></KeyButton>
    <KeyButton act="copyNames" small @press="then(() => copy(true))">Copy with names</KeyButton>
    <slot />
  </div>
  <div ref="part" class="stack grid-part" @keydown="keyed">
    <GridFind v-if="wanted !== null" ref="bar" v-model="wanted" :said="sayFound" @step="step" @close="leave" />
    <div v-if="saySorted" class="row note" role="status">
      <span class="grow">{{ saySorted }}</span>
      <KeyButton v-bind="tools ? { act: 'clearFilters' as const } : { alike: true as const }" small @press="asTheyCame">Back to the order they came in</KeyButton>
    </div>
    <div
      ref="box" class="grid" :class="{ 'is-finding': wanted !== null }" role="grid" tabindex="0" :aria-label="label" :aria-rowcount="-1" :aria-colcount="columns.length + 1" aria-multiselectable="true"
      :aria-activedescendant="(rows.length || at.row === HEAD) && drawn ? cellId(at.row, at.column) : undefined" @scroll.passive="look" @keydown="moved" @mousedown="pressed"
    >
      <div class="grid-all" role="rowgroup" :style="{ width: `${wide}px`, height: `${TOP + rows.length * ROW}px` }">
        <div class="grid-head" role="row" :aria-rowindex="1" :style="{ width: `${wide}px` }">
          <div class="grid-number" role="columnheader" :aria-colindex="1" :style="{ width: `${numbers}px` }" title="Pick all that came" @click="all('all')">#</div>
          <div
            v-for="column in columnsShown" :id="cellId(HEAD, column.at)" :key="column.at" class="grid-cell" role="columnheader" :aria-colindex="column.at + 2"
            :aria-sort="sorting?.column !== column.at ? undefined : sorting.way === 'up' ? 'ascending' : 'descending'"
            :class="[`is-${column.kind}`, { 'is-at': at.row === HEAD && at.column === column.at, 'is-sorted': sorting?.column === column.at }]"
            :style="{ left: left(column.at), width: width(column.at) }" :title="`${visible(column.name)} ${column.type}: a press sorts the rows that came, with Shift it picks the column`"
            @click="$event.shiftKey ? pickColumn(column.at) : sort(column.at)"
          >
            <span>{{ visible(column.name) }}</span><span class="grid-type">{{ column.type }}{{ sorting?.column !== column.at ? '' : sorting.way === 'up' ? ' ↑' : ' ↓' }}</span>
          </div>
        </div>
        <div v-for="{ cells, row, shown: place } in rowsShown" :key="(before ?? 0) + row" class="grid-row" role="row" :aria-rowindex="(before ?? 0) + place + 2" :style="{ top: `${TOP + place * ROW}px`, width: `${wide}px` }">
          <div class="grid-number" role="rowheader" :aria-colindex="1" :style="{ width: `${numbers}px` }" title="Pick the row" @click="to(place, at.column, $event.shiftKey), all('rows', $event.shiftKey)">{{ (before ?? 0) + row + 1 }}</div>
          <div
            v-for="column in columnsShown" :id="cellId(row, column.at)" :key="column.at" class="grid-cell" role="gridcell"
            :aria-colindex="column.at + 2" :aria-selected="isPicked(row, column.at)"
            :class="[`is-${column.kind}`, { 'is-none': cells[column.at] === null, 'is-empty': cells[column.at] === '', 'is-at': row === at.row && column.at === at.column, 'is-picked': picked && isPicked(row, column.at), 'is-hit': isHit(cells, column.at, words) }]"
            :style="{ left: left(column.at), width: width(column.at) }" @click="go(place, column.at, $event.shiftKey)" @dblclick="open"
          >
            {{ said(cells[column.at]) }}
          </div>
        </div>
      </div>
    </div>
    <span v-if="!tools && sayPicked" class="small" role="status">{{ sayPicked }}</span>
  </div>
  <FormBox v-if="shown" :title="`${visible(shown.column.name)}, row ${shown.row}`" @cancel="shown = null">
    <pre class="whole" tabindex="0">{{ visible(shown.text) }}</pre>
    <div class="row end">
      <span class="muted small grow">{{ shown.part ? `Only ${shown.part}` : many(shown.text.length, 'character') }}</span>
      <KeyButton act="copyText" @press="put([shown.column], [[shown.text]], false, shown.part ? `Copied ${shown.part}` : COPIED)">{{ shown.part ? 'Copy this part' : 'Copy all of it' }}</KeyButton>
      <KeyButton act="cancel" @press="shown = null">Close</KeyButton>
    </div>
  </FormBox>
</template>
