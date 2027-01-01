<script setup lang="ts">
// Pinned and Recent, at the top of a level's menu. They come with how the menu was left (`menu.ts`), so they are
// there as it is drawn; where they come later they stay closed until another page opens, and nothing moves.
//
// While its reader is in the menu (`held`), what shows in Recent stays where it is: a line that is clicked would
// else go from under the mouse, as what is open is not in it.
//
// A pin is moved with the mouse, or with the keys: Space picks it up, the arrows move it, Space sets it down and
// Esc puts it back. Nothing changes until it is set down.
import { computed, nextTick, ref, shallowReactive, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ACTS } from '../acts'
import KeyHint from '../components/KeyHint.vue'
import SaidWords from '../components/SaidWords.vue'
import { screenIn } from '../goto'
import { matches, useKey } from '../keys'
import { isLeftOpen, leave } from '../menu'
import { tell } from '../notices'
import { type Kept, pagesOf, type Pin, type Recent, usePages } from '../pages'
import { naming, usePinning } from '../pinning'
import { calledIn, isAt, keyOf, recentOf, wordOf } from '../quicks'
import { pageAt } from '../recent'
import { RECENT } from '../screens'
import { number } from '../text'
import QuickLine from './QuickLine.vue'

const props = defineProps<{ level: string; held: boolean }>()
type Name = 'Pinned' | 'Recent'
const route = useRoute()
const late = shallowReactive(new Set<Name>(pagesOf(props.level) ? [] : ['Pinned', 'Recent']))
const { pages, failure } = usePages(() => props.level, { again: true })
const { pin, takeOff, move, cannot } = usePinning(() => props.level)

// -- open or closed
const isOpen = (name: Name) => !late.has(name) && isLeftOpen(props.level, name, true)
function turn(name: Name): void {
  const opens = !isOpen(name)
  late.delete(name)
  leave(props.level, name, opens, true)
}
let isOther = false // another page opened since they came
watch([() => route.fullPath, () => props.held], ([path, held], [before]) => {
  isOther ||= path !== before
  if (isOther && !held && pages.value) late.clear()
})

// -- what stands in them
const here = computed(() => pageAt(route, null)?.page ?? null)
const isHere = (one: Kept) => here.value !== null && isAt(one, props.level, here.value)
const newest = computed(() => (pages.value ? recentOf(pages.value, props.level) : []))
const recent = shallowRef<Recent[]>(newest.value)
/** Those that show, with the names that they have now, but for one that was pinned meanwhile. */
function still(): Recent[] {
  const [now, pinned] = [new Map(pages.value?.recent.map((one) => [keyOf(one), one])), new Set(pages.value?.pins.map(keyOf))]
  return recent.value.filter((one) => !pinned.has(keyOf(one))).map((one) => now.get(keyOf(one)) ?? one)
}
watch([newest, () => props.held, pages], () => { recent.value = props.held && recent.value.length ? still() : newest.value }, { flush: 'sync' })
const toAll = computed(() => screenIn(props.level, RECENT))

// -- a pin that is moved
/** `from`, `to`: its place, from 0. `by`: what it is moved with; null once it is set down, and that is being kept. */
interface Carried { key: string; from: number; to: number; by: 'keys' | 'mouse' | null }
const carried = shallowRef<Carried | null>(null)
const pins = computed<Pin[]>(() => {
  const all = pages.value?.pins ?? []
  const one = all.find((other) => keyOf(other) === carried.value?.key)
  if (!one || !carried.value) return all
  const rest = all.filter((other) => other !== one)
  rest.splice(carried.value.to, 0, one)
  return rest
})
const isCarried = (one: Kept) => carried.value?.by && carried.value.key === keyOf(one)
const said = computed(() => {
  const { key, to, by } = carried.value ?? {}
  const one = by === 'keys' && pins.value.find((other) => keyOf(other) === key)
  return one ? `“${calledIn(one)}” is number ${(to ?? 0) + 1} of ${pins.value.length}.` : ''
})
function pickUp(one: Pin, by: 'keys' | 'mouse'): boolean {
  if (carried.value || cannot()) return false
  const at = pins.value.indexOf(one)
  carried.value = { key: keyOf(one), from: at, to: at, by }
  if (by === 'keys') tell(`“${calledIn(one)}” is picked up.`, { hint: 'Up and Down move it, Space sets it down, Esc puts it back.' })
  return true
}
const putBack = () => { if (carried.value?.by) carried.value = null }
async function carryTo(to: number): Promise<void> {
  const one = carried.value
  if (!one) return
  carried.value = { ...one, to: Math.min(Math.max(to, 0), pins.value.length - 1) }
  if (one.by !== 'keys') return
  await nextTick() // a browser takes the focus from what is moved
  toLine(one.key)
}
async function setDown(): Promise<void> {
  const [one, its] = [carried.value, pins.value[carried.value?.to ?? -1]]
  if (!one?.by || !its) return
  if (one.to === one.from) return putBack()
  const mine = (carried.value = { ...one, by: null })
  await move(its, one.to + 1)
  if (carried.value === mine) carried.value = null
  await nextTick()
  if (one.by === 'keys' && document.activeElement === document.body) toLine(one.key)
}

// -- the focus
const box = useTemplateRef('box')
const LINES = '.quick-line a.nav, .quick-all'
const lineOf = (key: string) => [...box.value?.querySelectorAll<HTMLElement>('.quick-line') ?? []].find((line) => line.dataset.quick === key)
const toLine = (key: string) => lineOf(key)?.querySelector<HTMLElement>('a')?.focus({ preventScroll: true })
/** Pin a line, or take its pin off: it goes from where it is, and the focus to the next one, else to the one before
 * or to the name of the list. */
async function turnPin(name: Name, one: Kept): Promise<void> {
  const list = lineOf(keyOf(one))?.closest('details')
  const all = [...list?.querySelectorAll<HTMLElement>(LINES) ?? []]
  const at = all.findIndex((line) => line.parentElement === lineOf(keyOf(one)))
  const had = document.activeElement
  const isIn = () => [had, document.body].includes(document.activeElement as HTMLElement)
  if (!await (name === 'Pinned' ? takeOff(one) : pin(one))) return
  await nextTick()
  if (!isIn() || lineOf(keyOf(one))?.closest('details') === list) return
  const to = [...all.slice(at + 1), ...all.slice(0, at).reverse()].find((line) => line.isConnected && !line.matches('.quick-all'))
  ;(to ?? list?.querySelector('summary'))?.focus({ preventScroll: true })
}
function nameIt(one: Pin): void {
  if (one.type === 'list' && one.page !== null) {
    if (!cannot()) naming.value = { level: props.level, page: one.page }
  } else if (one.id === null) tell('This pin has the name of its page. Only that of a filtered list takes one of its own.')
  else tell(`This pin has the name of its ${wordOf(one)}.`, { hint: 'Rename it on its own page, and the pin follows.' })
}

// -- the keys of a line (`SideNav.vue` has those of the whole menu)
const isPlain = ({ altKey, ctrlKey, metaKey, shiftKey }: KeyboardEvent) => !altKey && !ctrlKey && !metaKey && !shiftKey
const STEPS: Record<string, number> = { ArrowUp: -1, ArrowDown: 1, Home: -Infinity, End: Infinity }
const walked = ref<Name | null>(null) // the list whose line has the focus
function came({ target }: FocusEvent): void {
  walked.value = ((target as Element).closest<HTMLElement>('.quick-line')?.dataset.list as Name | undefined) ?? null
}
/** The focus left the menu with a pin in the air. What is moved in the page loses it too, for a moment. */
function left(): void {
  setTimeout(() => {
    if (box.value?.contains(document.activeElement)) return
    walked.value = null
    if (carried.value?.by === 'keys') putBack()
  })
}
function pressed(event: KeyboardEvent): void {
  const line = (event.target as Element).closest<HTMLElement>('.quick-line')
  const name = line?.dataset.list as Name | undefined
  const one = (name === 'Pinned' ? pins.value : recent.value).find((other) => keyOf(other) === line?.dataset.quick)
  if (!name || !one) return
  const take = () => {
    event.preventDefault()
    event.stopPropagation()
  }
  const { key } = event
  const held = carried.value?.by === 'keys' ? carried.value : null
  if (held) {
    const step = STEPS[key]
    if (/^(Shift|Control|Alt|AltGraph|Meta)$/.test(key)) return
    if (!isPlain(event) || !(step || [' ', 'Enter', 'Escape'].includes(key))) return putBack() // Tab, say, which leaves none in the air
    take()
    if (step) void carryTo(held.to + step)
    else if (!event.repeat) void (key === 'Escape' ? putBack() : setDown())
  } else if (matches(event, ACTS.pin)) {
    take()
    if (!event.repeat) void turnPin(name, one)
  } else if (name === 'Pinned' && (matches(event, ACTS.rename) || (key === ' ' && isPlain(event)))) {
    take()
    if (event.repeat) return
    if (key === ' ') pickUp(one as Pin, 'keys')
    else nameIt(one as Pin)
  }
}
const lines = computed<[does: string, keys: string][]>(() => {
  if (carried.value?.by === 'keys') return [['Move the pin', 'ArrowUp | ArrowDown'], ['Set it down', 'Space | Enter'], ['Put it back', 'Escape']]
  if (walked.value === 'Recent') return [['Pin it', ACTS.pin]]
  return walked.value ? [['Take the pin off', ACTS.pin], ['Pick it up, to move it', 'Space'], ['Give it a name', ACTS.rename]] : []
})
/** Whether a line that shows is the page that is open: the entry of its screen further down is that no more. */
const marks = computed(() => (isOpen('Pinned') && pins.value.some(isHere)) || (isOpen('Recent') && recent.value.some(isHere)))
defineExpose({ lines, marks })

// -- the mouse
const FAR = 5 // px, before a press is a move
const list = useTemplateRef('list')
let grabbed: { one: Pin; y: number; pointer: number } | null = null
let isDrop = false // the click that comes of the button going up is none
function grab(event: PointerEvent): void {
  isDrop = false
  const line = (event.target as Element).closest<HTMLElement>('.quick-line')
  const one = pins.value.find((other) => keyOf(other) === line?.dataset.quick)
  if (!one || event.button !== 0 || event.ctrlKey || event.shiftKey || event.metaKey || (event.target as Element).closest('button')) return
  grabbed = { one, y: event.clientY, pointer: event.pointerId }
}
function drag({ clientY, pointerId }: PointerEvent): void {
  if (!grabbed || pointerId !== grabbed.pointer) return
  if (carried.value?.by !== 'mouse') {
    if (Math.abs(clientY - grabbed.y) < FAR) return
    isDrop = true
    if (!pickUp(grabbed.one, 'mouse')) return void (grabbed = null)
    list.value?.setPointerCapture?.(pointerId)
  }
  const { top = 0, height = 0 } = list.value?.getBoundingClientRect() ?? {}
  void carryTo(Math.floor((clientY - top) / (height / pins.value.length)))
}
function drop({ type }: PointerEvent): void {
  if (!grabbed) return
  grabbed = null
  if (type === 'pointercancel') putBack()
  else if (carried.value?.by === 'mouse') void setDown()
}
function clicked(event: MouseEvent): void {
  if (!isDrop) return
  isDrop = false
  event.preventDefault()
  event.stopPropagation()
}
useKey(() => (carried.value?.by === 'mouse' ? 'cancel' : undefined), () => {
  grabbed = null
  putBack()
}, { does: () => 'Put the pin back' })
</script>

<template>
  <div ref="box" @keydown="pressed" @focusin="came" @focusout="left" @click.capture="clicked">
    <details class="quicks" :open="isOpen('Pinned')">
      <summary @click.prevent="turn('Pinned')">Pinned<span v-if="pages" class="count">{{ pins.length }}</span></summary>
      <div ref="list" class="quick-pins" @pointerdown="grab" @pointermove="drag" @pointerup="drop" @pointercancel="drop">
        <QuickLine v-for="(one, place) in pins" :key="keyOf(one)" :level="level" :one="one" :place="place + 1" :here="isHere(one)" :moving="!!isCarried(one)" @turn="turnPin('Pinned', one)" />
      </div>
      <p v-if="!pages" class="muted nav-note"><template v-if="failure">It can’t be told now what is pinned here. <SaidWords :text="failure.message" /></template><template v-else>Looking…</template></p>
      <p v-else-if="!pins.length" class="muted nav-note">Nothing pinned yet. <KeyHint act="pin" said /> on any page puts it here, and G with 1 to 9 opens it.</p>
    </details>
    <details class="quicks" :open="isOpen('Recent')">
      <summary @click.prevent="turn('Recent')">Recent<span v-if="pages" class="count">{{ recent.length }}</span></summary>
      <QuickLine v-for="one in recent" :key="keyOf(one)" :level="level" :one="one" :here="isHere(one)" @turn="turnPin('Recent', one)" />
      <p v-if="pages && !pages.opened" class="muted nav-note">The pages you open stand here, the newest first.</p>
      <RouterLink v-else-if="pages" class="nav quick-all" :to="toAll" :aria-current="route.path === toAll ? 'page' : undefined"><span class="nav-label">All of them</span><span class="count">{{ number(pages.opened) }}</span></RouterLink>
    </details>
    <span class="hidden" role="status">{{ said }}</span>
  </div>
</template>
