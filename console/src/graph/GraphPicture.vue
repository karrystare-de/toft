<script setup lang="ts">
// A graph: the picture, and the same as a list that a keyboard and a screen reader go through. The
// one that both the knowledge graph and an artifact's page show. One of its artifacts is picked at
// most: the arrows go from it along its links.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import type { Drawing } from './draw'
import { place } from './layout'
import { degreesOf, litOf } from './lit'
import { drawWhenLoaded } from './load'
import { besideName, calledOf, nameOf, tipOf } from './look'
import { keepPlaces, placesOf } from './places'
import type { GraphLink, GraphNode } from './shapes'
import { type Arrow, isArrow, toward, WHERE } from './walk'
import { usePartKeys } from '../keys'
import { labelOf } from '../levels'
import { isDark } from '../look'
import { visible } from '../text'

const props = defineProps<{
  /** What it is of, for who does not see it. */
  label: string
  level: string
  nodes: readonly GraphNode[]
  links: readonly GraphLink[]
  /** Which picture it is: one of the same name has its artifacts where they were. */
  picture: string
  /** The question it answers: with another one, all of it is in sight again. */
  asked?: string
  /** The one it is the neighbours of. */
  middle?: string | null
  /** Those that stand out, while something is looked for by name. */
  matches?: ReadonlySet<string> | null
  /** Whether the mouse's wheel zooms. */
  wheel?: boolean
}>()
const picked = defineModel<string | null>('picked', { default: null })
const emit = defineEmits<{ open: [node: GraphNode] }>()

const SLICE = 12 // ms of work before the page has its turn
const box = useTemplateRef('box')
const drawn = useTemplateRef('drawn')
const names = useTemplateRef('names')
const drawing = shallowRef<Drawing | null>(null)
const failure = shallowRef<Failure | null>(null)
const over = ref<string | null>(null)
const scale = ref(1)
const ready = ref(false)
const onPaper = ref(false)

const byId = computed(() => new Map(props.nodes.map((node) => [node.id, node])))
/** Those with both ends here: a run is in no picture. */
const joins = computed(() => props.links.filter(({ source, target }) => byId.value.has(source) && byId.value.has(target)))
const degrees = computed(() => degreesOf(joins.value))
const at = computed(() => (picked.value !== null && byId.value.has(picked.value) ? picked.value : null))
const lit = computed(() => litOf(joins.value, over.value ?? (props.matches ? null : at.value), props.matches ?? null))

let left = false
let turn = 0
/** Draw what there is now, or say why that is not possible. */
async function arrange(): Promise<void> {
  try {
    await drawNow()
  } catch (error) {
    failure.value = failureOf(error)
  }
}
async function drawNow(): Promise<void> {
  const mine = (turn += 1)
  const [nodes, links, asked, middle, picture] = [props.nodes, joins.value, props.asked, props.middle ?? null, props.picture]
  const late = () => left || mine !== turn // another answer came meanwhile
  const placing = place(nodes.map(({ id }) => id), links.map(({ source, target }) => [source, target]), placesOf(picture))
  while (placing.go(SLICE)) {
    await new Promise((resolve) => { setTimeout(resolve) })
    if (late()) return
  }
  const places = placing.places()
  keepPlaces(picture, places)
  drawing.value?.show(nodes, links, places, middle, asked !== shown.asked || picture !== shown.picture)
  shown = { asked, picture, places }
  ready.value = true
}
let shown: { asked?: string; picture?: string; places: ReturnType<typeof placesOf> } = { places: new Map() }

onMounted(async () => {
  try {
    const opened = await drawWhenLoaded(() => (!left && drawn.value && names.value
      ? {
          box: drawn.value, names: names.value, isDark: isDark.value, wheel: !!props.wheel,
          pressed: (id) => { picked.value = id }, opened: open, over: (id) => { over.value = id }, zoomed: (now) => { scale.value = now },
          tip: (id) => { const node = byId.value.get(id); return node ? tipOf(node, visible(labelOf(props.level))) : '' },
        }
      : null))
    if (!opened) return
    drawing.value = opened
    await arrange()
  } catch (error) {
    failure.value = failureOf(error)
  }
})
// a canvas has its colours from the time it was drawn; paper is light, and waits for nothing
const print = () => { onPaper.value = true }
const printed = () => { onPaper.value = false }
watch(() => isDark.value && !onPaper.value, (is) => drawing.value?.recolour(is), { flush: 'sync' })
onMounted(() => { window.addEventListener('beforeprint', print); window.addEventListener('afterprint', printed) })
onBeforeUnmount(() => {
  window.removeEventListener('beforeprint', print)
  window.removeEventListener('afterprint', printed)
  left = true
  drawing.value?.close()
})
watch([() => props.nodes, () => props.links, () => props.picture], () => { if (drawing.value) void arrange() })
watch([lit, at, over, ready], () => drawing.value?.light(lit.value, at.value, over.value))
watch(byId, () => { if (over.value !== null && !byId.value.has(over.value)) over.value = null })

function open(id: string): void {
  const node = byId.value.get(id)
  if (node) emit('open', node)
}

// -- the list, and the keys -------------------------------------------------------------------
const uid = useId()
const listed = computed(() => [...props.nodes].sort((a, b) => nameOf(a).localeCompare(nameOf(b))))
/** What PgUp and PgDn go through: those that were looked for, when some were. */
const through = computed(() => { const { matches } = props; return matches ? listed.value.filter(({ id }) => matches.has(id)) : listed.value })
const optionOf = (id: string) => `${uid}-${listed.value.findIndex((node) => node.id === id)}`
const says = (node: GraphNode): string => {
  const links = degrees.value.get(node.id) ?? 0
  return [nameOf(node), visible(calledOf(node)), ...besideName(node), `${links} link${links === 1 ? '' : 's'}`].join(', ')
}
function go(id: string | null | undefined): void {
  if (!id) return
  picked.value = id
  drawing.value?.reveal(id)
}
/** Where the keyboard starts: at the one in the middle, or the one with the most links. */
const first = () => props.middle && byId.value.has(props.middle)
  ? props.middle
  : listed.value.reduce<GraphNode | null>((best, node) => (best && (degrees.value.get(best.id) ?? 0) >= (degrees.value.get(node.id) ?? 0) ? best : node), null)?.id
const neighbours = (id: string) => litOf(joins.value, id, null)?.nodes ?? new Set<string>()
/** Why an arrow went nowhere, for eyes and ears; said again when it is pressed again. */
const told = ref('')
watch(at, () => { told.value = '' })
async function tell(what: string): Promise<void> {
  told.value = ''
  await nextTick()
  told.value = what
}
/** An arrow follows a link; `any`: it goes to the nearest one, linked or not. */
function follow(here: string, arrow: Arrow, any: boolean): void {
  const to = toward(here, arrow, shown.places, any ? null : neighbours(here))
  const node = byId.value.get(here)
  if (to !== null) go(to)
  else if (any) void tell(`Nothing is ${WHERE[arrow]}.`)
  else if (node) void tell(`${nameOf(node)} is linked to nothing ${WHERE[arrow]}. Shift and the same arrow goes to the nearest one.`)
}
function keyed(event: KeyboardEvent): void {
  if (event.altKey || event.ctrlKey || event.metaKey) return
  const { key } = event
  const here = at.value
  const all = through.value
  const where = all.findIndex(({ id }) => id === here)
  if (isArrow(key) && here !== null) follow(here, key, event.shiftKey)
  else if (isArrow(key)) go(first())
  else if (key === ' ') go(here ?? first())
  else if (key === 'Home') go(all[0]?.id)
  else if (key === 'End') go(all.at(-1)?.id)
  else if (key === 'PageDown') go(all[Math.min(where + 1, all.length - 1)]?.id)
  else if (key === 'PageUp') go(all[Math.max(where - 1, 0)]?.id)
  else if (key === 'Enter' && here !== null) open(here)
  else if (key === 'Escape' && here !== null) picked.value = null
  else if (key === '+' || key === '=') drawing.value?.zoom(CLOSER)
  else if (key === '-') drawing.value?.zoom(1 / CLOSER)
  else if (key === '0') drawing.value?.fit()
  else return
  event.preventDefault()
}
const CLOSER = 1.25
usePartKeys({
  name: 'In the graph', at: () => box.value, later: 'Tab goes into the graph. F1 there shows its keys.',
  lines: () => (at.value === null
    ? [['Start in the middle', 'Space'], ...WALK]
    : [['Follow a link that way', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], ['To the nearest that way', 'Shift+ArrowUp | Shift+ArrowDown | Shift+ArrowLeft | Shift+ArrowRight'], ['Open it', 'Enter'], ['Let it go', 'Escape'], ...WALK]),
})
const WALK = [['First by name, last by name', 'Home | End'], ['The one before, the next one', 'PageUp | PageDown'], ['Closer, further, all of it', '+ | - | 0']] as const
const focus = () => box.value?.focus({ preventScroll: true })
defineExpose({
  focus, go, scale, toFirst: () => { go(through.value[0]?.id); focus() }, closer: () => drawing.value?.zoom(CLOSER), further: () => drawing.value?.zoom(1 / CLOSER),
  fit: () => drawing.value?.fit(),
})
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <!-- Cytoscape takes the focus from the page as it is pressed: it goes to the list -->
  <template v-else>
  <div
    ref="box" class="graph" role="listbox" tabindex="0" :aria-label="label" :aria-busy="!ready || undefined"
    :aria-activedescendant="at === null ? undefined : optionOf(at)" @keydown="keyed" @mousedown="focus" @touchend="focus"
  >
    <div ref="drawn" class="graph-drawn" aria-hidden="true" />
    <canvas ref="names" class="graph-names" aria-hidden="true" />
    <ul class="hidden" role="presentation">
      <li v-for="(node, number) in listed" :id="`${uid}-${number}`" :key="node.id" role="option" :aria-selected="node.id === at">{{ says(node) }}</li>
    </ul>
    <span v-if="!ready" class="graph-wait muted">Drawing it…</span>
  </div>
  <p class="graph-says small" role="status">{{ told }}</p>
  </template>
</template>
