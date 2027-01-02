<script setup lang="ts">
// Pinned and Recent, at the top of a level's menu. The page waits a moment for them as its level opens (`menu.ts`),
// so they are there as it is drawn; where they come later they stay closed until another page opens, and nothing moves.
//
// While its reader is in the menu (`held`), what shows in Recent stays where it is: a line that is clicked would
// else go from under the mouse, as what is open is not in it. A pin is moved by `carrying.ts`.
import { computed, nextTick, ref, shallowReactive, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ACTS } from '../acts'
import KeyHint from '../components/KeyHint.vue'
import SaidWords from '../components/SaidWords.vue'
import { focusIfLost } from '../focus'
import { screenIn } from '../goto'
import { matches } from '../keys'
import { isLeftOpen, leave } from '../menu'
import { tell } from '../notices'
import { type Kept, pagesOf, type Pin, type Recent, usePages } from '../pages'
import { naming, usePinning } from '../pinning'
import { isAt, keyOf, recentOf, wordOf } from '../quicks'
import { pageAt } from '../recent'
import { RECENT } from '../screens'
import { number } from '../text'
import CarriedPin from './CarriedPin.vue'
import { useCarrying } from './carrying'
import QuickLine from './QuickLine.vue'

const props = defineProps<{ level: string; held: boolean }>()
type Name = 'Pinned' | 'Recent'
const NONE: readonly Pin[] = []
const route = useRoute()
const late = shallowReactive(new Set<Name>(pagesOf(props.level) ? [] : ['Pinned', 'Recent']))
const { pages, failure } = usePages(() => props.level)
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

const list = useTemplateRef('list')
const { pins, isCarried, said, pickUp, putBack, byKeys, steer, byMouse, grab, drag, drop, clicked, letGo } = useCarrying({
  all: () => pages.value?.pins ?? NONE, list: () => list.value, cannot, move,
})

// -- the focus
const box = useTemplateRef('box')
const LINES = '.quick-line a.nav, .quick-all'
const turnPin = (name: Name, one: Kept) => void (name === 'Pinned' ? takeOff(one) : pin(one))
/** A line that has the focus may be moved, by whomever, and a browser takes the focus from what is moved: it has it
 * again. When it goes, the next one has it, else the one before or the name of the list. */
watch([pins, recent], async () => {
  const line = document.activeElement?.closest<HTMLElement>('.quick-line')
  const list = box.value?.contains(line ?? null) && line?.closest('details')
  if (!line || !list) return
  const all = [...list.querySelectorAll<HTMLElement>(LINES)]
  const at = all.findIndex((one) => line.contains(one))
  await nextTick()
  const to = [all[at], ...all.slice(at + 1), ...all.slice(0, at).reverse()].find((one) => one?.isConnected && !one.matches('.quick-all'))
  focusIfLost(to ?? list.querySelector('summary'))
})
function nameIt(one: Pin): void {
  if (one.type === 'list' && one.page !== null) {
    if (!cannot()) naming.value = { level: props.level, page: one.page }
  } else if (one.id === null) tell('This pin has the name of its page. Only that of a filtered list takes one of its own.')
  else tell(`This pin has the name of its ${wordOf(one)}.`, { hint: 'Rename it on its own page, and the pin follows.' })
}

// -- the keys of a line (`SideNav.vue` has those of the whole menu)
const isPlain = ({ altKey, ctrlKey, metaKey, shiftKey }: KeyboardEvent) => !altKey && !ctrlKey && !metaKey && !shiftKey
const walked = ref<Name | null>(null) // the list whose line has the focus
function came({ target }: FocusEvent): void {
  walked.value = ((target as Element).closest<HTMLElement>('.quick-line')?.dataset.list as Name | undefined) ?? null
}
/** The focus left the menu with a pin in the air. What is moved in the page loses it too, for a moment. */
function left(): void {
  setTimeout(() => {
    if (box.value?.contains(document.activeElement)) return
    walked.value = null
    if (byKeys.value) putBack()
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
  if (byKeys.value) {
    if (/^(Shift|Control|Alt|AltGraph|Meta)$/.test(key)) return
    if (steer(event, isPlain(event))) take()
  } else if (matches(event, ACTS.pin)) {
    take()
    if (!event.repeat) turnPin(name, one)
  } else if (name === 'Pinned' && (matches(event, ACTS.rename) || (key === ' ' && isPlain(event)))) {
    take()
    if (event.repeat) return
    if (key === ' ') pickUp(one as Pin, 'keys')
    else nameIt(one as Pin)
  }
}
const lines = computed<[does: string, keys: string][]>(() => {
  if (byKeys.value) return [['Move the pin', 'ArrowUp | ArrowDown'], ['Set it down', 'Space | Enter'], ['Put it back', 'Escape']]
  if (walked.value === 'Recent') return [['Pin it', ACTS.pin]]
  return walked.value ? [['Take the pin off', ACTS.pin], ['Pick it up, to move it', 'Space'], ['Give it a name', ACTS.rename]] : []
})
/** Whether a line that shows is the page that is open: the entry of its screen further down is that no more. */
const marks = computed(() => (isOpen('Pinned') && pins.value.some(isHere)) || (isOpen('Recent') && recent.value.some(isHere)))
defineExpose({ lines, marks })
</script>

<template>
  <div ref="box" @keydown="pressed" @focusin="came" @focusout="left" @click.capture="clicked">
    <CarriedPin v-if="byMouse" @back="letGo" />
    <details class="quicks" :open="isOpen('Pinned')">
      <summary @click.prevent="turn('Pinned')">Pinned<span v-if="pages" class="count">{{ pins.length }}</span></summary>
      <div ref="list" class="quick-pins" @pointerdown="grab" @pointermove="drag" @pointerup="drop" @pointercancel="drop">
        <QuickLine v-for="(one, place) in pins" :key="keyOf(one)" :level="level" :one="one" :place="place + 1" :here="isHere(one)" :moving="isCarried(one)" @turn="turnPin('Pinned', one)" />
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
