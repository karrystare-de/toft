<script setup lang="ts">
// The menu: in a level Pinned and Recent, then the groups of screens; at Global its own pages and the levels.
//
// Nothing moves under the mouse, nor under who walks it with the keys. While one of them is in it, a line stays
// where it was clicked, though Recent has nothing that is open, and no group closes over it.
import { computed, nextTick, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import KeyHint from '../components/KeyHint.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { screenIn } from '../goto'
import { followLost } from '../focus'
import { usePartKeys } from '../keys'
import { isLeftOpen, leave, narrow, turnMenu } from '../menu'
import { GLOBAL, type Group, GROUPS, RUNS, type Screen, screenAt, STORAGE } from '../screens'
import { foundIn } from './findings'
import GlobalMenu from './GlobalMenu.vue'
import LookSwitch from './LookSwitch.vue'
import QuickLists from './QuickLists.vue'
import ToAll from './ToAll.vue'
import { going, saidOf } from './going'
import { running } from './running'

const props = defineProps<{ level: string | null }>()
const route = useRoute()

const open = computed(() => {
  const path = route.path.startsWith('/global')
    ? route.path.split('/').slice(2).join('/') || GLOBAL.path
    : route.path.split('/').slice(3).join('/')
  return screenAt(path)
})
/** The group of the screen the reader is on shows it, unless they closed it since they came there. */
const closedHere = ref(false)
watch(open, () => { closedHere.value = false })
const isHere = (group: Group) => !!open.value && group.screens.includes(open.value)
/** Those that were open as the reader came into the menu. */
const stays = shallowRef<ReadonlySet<string>>(new Set())
const isOpen = (group: Group) => (isHere(group) ? !closedHere.value : stays.value.has(group.name) || isLeftOpen(props.level, group.name))
/** The browser would turn it by itself, and Vue once more. One that finding in the page opened is open. */
function turn(group: Group, { currentTarget }: Event): void {
  const box = (currentTarget as HTMLElement).parentElement as HTMLDetailsElement
  const opens = !box.open
  if (isHere(group)) closedHere.value = !opens
  if (props.level !== null) leave(props.level, group.name, opens)
  stays.value = new Set([...stays.value].filter((name) => name !== group.name))
  box.open = opens
}
/** What a screen has now, as a count and its word: beside the screen, and beside its group while that is closed. */
const counts = computed(() => new Map<Screen, { count: number; word: string }>([
  ...(running.value ? [[RUNS, { count: running.value, word: 'running' }] as const] : []),
  ...(props.level && foundIn.get(props.level) ? [[STORAGE, { count: foundIn.get(props.level) ?? 0, word: 'found by Doctor' }] as const] : []),
]))
/** What a group says of its screens as long as it is closed. */
const countsIn = (group: Group) => (isOpen(group) ? [] : group.screens.flatMap((screen) => counts.value.get(screen) ?? []))
/** With a space before what it says: a browser tells a screen reader of none that is a text of its own. */
const nameOf = (group: Group) => (countsIn(group).length ? `${group.name} ` : group.name)

/** It scrolls by itself: the screen one is on is in sight in it. */
const nav = useTemplateRef('nav')
const reveal = () => { if (!held.value) nav.value?.querySelector('[aria-current=page]')?.scrollIntoView?.({ block: 'nearest' }) }
onMounted(reveal)
watch(open, () => nextTick(reveal))

// -- who is in it
const byMouse = ref(false)
const byKeys = ref(false)
const held = computed(() => byMouse.value || byKeys.value)
watch([held, () => props.level], ([is]) => { stays.value = new Set(is ? GROUPS.filter(isOpen).map(({ name }) => name) : []) })
/** It left, if the focus is not only on its way from one line to another. */
function left(): void {
  setTimeout(() => { byKeys.value &&= !!nav.value?.contains(document.activeElement) })
}
const quick = useTemplateRef('quick')
// a line of Recent goes once the mouse has left, when its page is open: the focus is in that then
followLost(() => [held.value, route.path], () => document.querySelector<HTMLElement>('main'))

// -- walked with the keys
const LINES = 'summary, a.nav'
const shownLines = () => [...nav.value?.querySelectorAll<HTMLElement>(LINES) ?? []].filter((one) => one.tagName === 'SUMMARY' || !one.closest('details:not([open])'))
function walk(event: KeyboardEvent): void {
  if (/^(Shift|Control|Alt|AltGraph|Meta)$/.test(event.key)) return
  byKeys.value = true
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const by = { ArrowUp: -1, ArrowDown: 1, Home: -Infinity, End: Infinity }[event.key]
  if (!by) return
  event.preventDefault()
  const all = shownLines()
  const at = all.findIndex((one) => one === document.activeElement)
  const to = all[Math.min(Math.max(at + by, 0), all.length - 1)]
  to?.focus({ preventScroll: true })
  to?.scrollIntoView?.({ block: 'nearest' })
}
usePartKeys({
  name: 'In the menu', at: () => nav.value, takes: ['pin', 'rename'], // a line is pinned and named as the page is
  later: 'Tab leads to it, and the arrows walk it from there.',
  lines: () => [['Walk the menu', 'ArrowUp | ArrowDown'], ['Open it', 'Enter'], ...quick.value?.lines ?? []],
})
</script>

<template>
  <nav
    ref="nav" class="side-menu" aria-label="toft console" :class="{ lit: going !== null }" @keydown="walk" @focusout="left"
    @pointerenter="byMouse = true" @pointerleave="byMouse = false" @pointerdown="byKeys = false"
  >
    <div class="brand">
      <ToAll :level="level" /><span class="grow" />
      <KeyButton act="foldMenu" look="icon" small :label="narrow ? 'Close the menu' : 'Fold the menu'" data-turns-menu @press="turnMenu">
        <ShapeIcon shape="menu" />
      </KeyButton>
    </div>
    <GlobalMenu v-if="level === null" :open="open" />
    <QuickLists v-else :key="level" ref="quick" :level="level" :held="held" />
    <details v-for="group in level === null ? [] : GROUPS" :key="group.name" class="menu-group" :open="isOpen(group)">
      <summary @click.prevent="turn(group, $event)">{{ nameOf(group) }}<span v-for="{ count, word } in countsIn(group)" :key="word" class="badge" :title="`${count} ${word}`">{{ count }}<span class="hidden">{{ ` ${word}` }}</span></span><span class="count">{{ group.screens.length }}</span></summary>
      <RouterLink
        v-for="screen in group.screens" :key="screen.path" class="nav" :class="{ later: !screen.pages }"
        :to="screenIn(level, screen)" :title="screen.go && saidOf(screen.go) + (screen.pages ? '' : '. Not built yet')" :aria-current="screen !== open ? undefined : quick?.marks ? 'true' : 'page'"
      >
        <span class="number">{{ screen.number }}</span><span class="nav-label">{{ screen.label }}</span>
        <span v-if="!screen.pages" class="hidden">(not built yet)</span>
        <span v-else-if="counts.has(screen)" class="badge">{{ counts.get(screen)?.count }}<span class="hidden">{{ ` ${counts.get(screen)?.word}` }}</span></span>
        <span v-if="screen.go" class="go-key" aria-hidden="true">{{ screen.go }}</span>
      </RouterLink>
    </details>
    <LookSwitch />
    <p class="muted nav-note"><KeyHint act="keys" said /> shows the keys of this page. G and a letter goes to a screen{{ level === null ? '' : ', G and 1 to 9 to a pin' }}.</p>
  </nav>
</template>
