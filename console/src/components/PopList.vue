<script setup lang="ts">
// A list that a button opens under itself, over the page: the focus goes into it, the arrows walk its
// buttons, and Esc closes it. `close` says whether the focus goes back to the button: it does not when
// it went elsewhere by itself. It stays inside the page's edge, and goes above its button where there
// is no room below. In a table it is cut off by nothing, as neither it nor its place is positioned.
import { nextTick, onMounted, ref, useTemplateRef } from 'vue'
import { wentOver } from '../focus'
import { useKey, useOwnKeys, usePartKeys } from '../keys'

/** `across`: how many stand side by side. */
const props = withDefaults(defineProps<{ name: string; across?: number }>(), { across: 1 })
const emit = defineEmits<{ close: [back: boolean] }>()
useOwnKeys()
const box = useTemplateRef('box')
const buttons = () => [...box.value?.querySelectorAll('button') ?? []]
useKey(() => 'cancel', () => emit('close', true), { does: () => 'Close it' })
usePartKeys({
  name: 'In the list', at: () => box.value, later: 'The arrows walk what is open.',
  lines: () => [['Walk it', props.across > 1 ? 'ArrowLeft | ArrowRight | ArrowUp | ArrowDown' : 'ArrowUp | ArrowDown'], ['Take it', 'Enter']],
})
function walk(event: KeyboardEvent): void {
  const { across } = props
  const by = { ArrowUp: -across, ArrowDown: across, ...(across > 1 ? { ArrowLeft: -1, ArrowRight: 1 } : {}) }[event.key]
  if (!by || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  event.preventDefault()
  const all = buttons()
  all[all.findIndex((one) => one === document.activeElement) + by]?.focus()
}
function left({ relatedTarget: to }: FocusEvent): void {
  // its own button closes it itself; the sheet of keys, or the menu, gives the focus back to it
  if (to instanceof Element ? box.value?.parentElement?.contains(to) || wentOver(to) : !document.hasFocus()) return
  emit('close', false)
}

const EDGE = 12 // px, to the edge of the page
const past = ref(0) // px that it would be past it
const up = ref(false)
onMounted(async () => {
  const { left: from, right, top, bottom, height } = box.value?.getBoundingClientRect() ?? new DOMRect()
  const { clientWidth, clientHeight } = document.documentElement
  const side = box.value?.closest('.panes > *') // of two pages, which may have a scrollbar of its own
  const edge = side ? side.getBoundingClientRect().left + side.clientLeft + side.clientWidth : clientWidth
  past.value = Math.max(0, Math.min(right + EDGE - edge, from - EDGE))
  up.value = bottom > clientHeight && top > height + 2 * EDGE + (document.querySelector('header')?.offsetHeight ?? 0)
  await nextTick()
  const now = box.value?.querySelector<HTMLElement>('[aria-checked=true], [aria-current=true]')
  ;(now ?? buttons()[0])?.focus()
})
</script>

<template>
  <div
    ref="box" class="pop-list" :class="{ up }" role="group" :aria-label="name" :style="past ? { marginLeft: `${-past}px` } : undefined"
    @keydown="walk" @focusout="left"
  >
    <slot />
  </div>
</template>
