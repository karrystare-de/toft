<script setup lang="ts">
// The outline beside a text: its headings, one of them marked as the one its reader is under, which the list
// keeps in sight. A press goes there, and so does the field over it by some words of one: the arrows walk the
// list while the focus stays in the field. It takes no focus by itself, and scrolls nothing but its own list.
import { computed, onMounted, ref, useTemplateRef, watch } from 'vue'
import KeyHint from '../../components/KeyHint.vue'
import MarkedText from '../../components/MarkedText.vue'
import type { Outlined } from '../../editor/heads'
import { focusedNow, useKey, usePartKeys } from '../../keys'
import { holds, marked, wordsOf } from '../../marks'
import { usePicker } from '../../picker'
import { number, visible } from '../../text'

/** Null while the text is on its way. */
const props = defineProps<{ outlined: Outlined | null }>()
const emit = defineEmits<{ go: [nth: number] }>()
const MOST = 500
const DEEPEST = 4

const field = useTemplateRef('field')
const list = useTemplateRef('list')
const typed = ref('')
const isIn = ref(false)
const words = computed(() => wordsOf(typed.value))
/** Each by its words, and by which of those with the same words it is: so it stays itself as others come. */
const all = computed(() => {
  const same = new Map<string, number>()
  return (props.outlined?.heads ?? []).map(({ said, depth }, nth) => {
    const before = same.get(said) ?? 0
    same.set(said, before + 1)
    return { key: `${before} ${said}`, nth, said: visible(said), depth: Math.min(depth, DEEPEST) }
  })
})
const found = computed(() => (words.value.length ? all.value.filter(({ said }) => holds(said, words.value)) : all.value))
const picks = computed(() => found.value.slice(0, MOST))
const { id, chosen, active, optionId, move } = usePicker(() => picks.value, () => isIn.value)

function came(): void {
  isIn.value = true
  if (!words.value.length) chosen.value = all.value[props.outlined?.now ?? -1]?.key ?? null // the arrows go on from here
}
function left(): void {
  isIn.value = false
  chosen.value = null // or a heading that changes while somebody types would scroll the page to it
}
function go({ nth }: { nth: number }): void {
  typed.value = ''
  emit('go', nth)
}
function enter(event: KeyboardEvent): void {
  if (!event.isComposing && active.value) go(active.value)
}

/** Scrolls the list so far that the one its reader is under shows, and nothing around the list. */
function keepInSight(): void {
  const one = list.value?.querySelector('[aria-current]')
  if (!list.value || !one || isIn.value) return
  const [box, its] = [list.value.getBoundingClientRect(), one.getBoundingClientRect()]
  if (its.top < box.top) list.value.scrollTop -= box.top - its.top + its.height
  else if (its.bottom > box.bottom) list.value.scrollTop += its.bottom - box.bottom + its.height
}
watch(() => all.value[props.outlined?.now ?? -1]?.key, keepInSight, { flush: 'post' })
onMounted(keepInSight)

const focus = () => field.value?.focus()
useKey(() => 'filter', focus, { does: () => (focusedNow() === field.value ? '' : 'To a heading'), enabled: () => !!field.value })
usePartKeys({
  name: 'In the outline', at: () => field.value, later: 'Alt+Q goes to its field. The arrows walk the headings from there.',
  lines: () => [['Walk the headings', 'ArrowUp | ArrowDown'], ...(active.value ? [['Go to it', 'Enter'] as const] : [])],
})
defineExpose({ focus })
</script>

<template>
  <p v-if="outlined && !all.length" class="muted small">No heading yet. A line that begins with # and a space is one, and shows here.</p>
  <template v-else>
    <label class="field">
      <input
        ref="field" v-model="typed" type="search" role="combobox" aria-autocomplete="list" aria-expanded="true" aria-label="To a heading" placeholder="To a heading" maxlength="200"
        autocomplete="one-time-code" form="nowhere" :aria-controls="`${id}-list`" :aria-activedescendant="optionId(active)"
        @focus="came" @blur="left" @input="chosen = null" @keydown.down.exact.prevent="move(1)" @keydown.up.exact.prevent="move(-1)" @keydown.enter.exact.prevent="enter"
      >
      <KeyHint act="filter" />
    </label>
    <div :id="`${id}-list`" ref="list" class="outline-list" role="listbox" aria-label="Headings">
      <span
        v-for="one in picks" :id="optionId(one)" :key="one.key" class="palette-pick" role="option" :style="{ '--depth': one.depth }"
        :aria-selected="one === active" :aria-current="one.nth === outlined?.now ? 'location' : undefined" @mousedown.prevent @click="go(one)"
      ><span class="palette-label"><MarkedText :pieces="marked(one.said, words)" /></span></span>
    </div>
    <p v-if="!found.length && outlined" class="muted small">No heading has these words.</p>
    <p v-else-if="found.length > picks.length" class="muted small">{{ number(found.length - picks.length) }} more: type some words of one.</p>
  </template>
</template>
