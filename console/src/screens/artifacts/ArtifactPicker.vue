<script setup lang="ts">
// Pick an artifact by part of its name: the newest of its type before any text. The arrows move,
// Enter picks, Esc leaves things as they are.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import LevelDot from '../../components/LevelDot.vue'
import MarkedText from '../../components/MarkedText.vue'
import { usePartKeys } from '../../keys'
import { marked, wordsOf } from '../../marks'
import { usePicker } from '../../picker'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { Picked as One } from './picked'

const props = defineProps<{ level: string; label: string; type?: string; own?: boolean; except: string; without?: string; /** What was typed in it before. */ begin?: string }>()
const picked = defineModel<One | null>({ required: true })
const emit = defineEmits<{ /** What the field has now, before one is picked. */ typed: [text: string] }>()

const SHOWN = 9
const typed = ref(props.begin ?? '')
const asked = ref(typed.value.trim())
let pause: number | undefined
watch(typed, (text) => {
  clearTimeout(pause)
  picked.value = null
  emit('typed', text.trim())
  chosen.value = null
  pause = window.setTimeout(() => { asked.value = text.trim() }, 80)
})
onBeforeUnmount(() => clearTimeout(pause))
const found = shallowRef<{ of: string; all: One[] }>({ of: '', all: [] })
const { failure } = usePoll({
  ask: async (signal) => {
    const of = asked.value
    const own = props.own && props.level !== 'personal' ? 'tenant' : null
    const narrow = { type: props.type, limit: props.without ? 5 * SHOWN : SHOWN } // some of them are left out here
    const { artifacts } = of
      ? await get<{ artifacts: One[] }>(inLevel(props.level, 'search'), { ...narrow, level: own, text: of, part: true }, signal)
      : await get<{ artifacts: One[] }>(inLevel(props.level, 'artifacts'), { ...narrow, level: own ?? 'all' }, signal)
    return { of, all: artifacts.filter((one) => one.id !== props.except && one.type !== props.without).slice(0, SHOWN) }
  },
  got: (answer) => { found.value = answer },
  every: () => null,
  key: () => asked.value,
  own: 'failure',
})
const picks = computed(() => found.value.all.map((one) => ({ ...one, key: one.id })))
const open = ref(!picked.value) // one that was picked before is there: nothing is to be picked
/** What is shown is of an earlier text: none of it can be picked. */
const waiting = computed(() => typed.value.trim() !== found.value.of && !picked.value)
const { id, chosen, active, optionId, move } = usePicker(() => (waiting.value ? [] : picks.value), () => true)
function pick(one: One | undefined): void {
  if (!one || waiting.value) return
  picked.value = one
  open.value = false
}
/** Enter takes the one that is marked; once one is taken it is the form's. */
function enter(event: KeyboardEvent): void {
  if (picked.value) return
  event.preventDefault()
  event.stopPropagation()
  pick(active.value)
}
const box = useTemplateRef('box')
onMounted(() => box.value?.focus())
usePartKeys({
  name: 'In the list', at: () => box.value, later: 'The arrows walk the list from its field.',
  lines: () => [['Walk the list', 'ArrowUp | ArrowDown'], ...(picked.value ? [] : [['Take it', 'Enter'] as const])],
})
const shown = computed({
  get: () => (picked.value ? picked.value.name : typed.value),
  set: (text) => {
    open.value = true
    picked.value = null // also when it says again what was typed before one was picked
    typed.value = text
  },
})
</script>

<template>
  <span class="picker">
    <span class="field short">
      <input
        ref="box" v-model="shown" type="text" role="combobox" :aria-label="label" :placeholder="label" autocomplete="one-time-code" form="nowhere" maxlength="500"
        :aria-expanded="open" aria-autocomplete="list" :aria-controls="`${id}-list`" :aria-activedescendant="open ? optionId(active) : undefined"
        @keydown.down.exact.prevent="move(1)" @keydown.up.exact.prevent="move(-1)" @keydown.enter.exact="enter"
      >
    </span>
    <span v-if="open" :id="`${id}-list`" class="picker-list" role="listbox" :aria-label="label" :aria-busy="waiting">
      <span
        v-for="one in picks" :id="optionId(one)" :key="one.key" class="palette-pick" :class="{ 'is-old': waiting }" role="option" :aria-disabled="waiting || undefined" :aria-selected="one === active"
        @mousedown.prevent @click="pick(one)"
      >
        <LevelDot :personal="one.read_only" said />
        <span class="palette-label"><MarkedText :pieces="marked(one.name, wordsOf(typed))" /></span>
        <span class="palette-hint">{{ visible(one.type) }}</span>
      </span>
      <ErrorBox v-if="failure" :issue="failure" />
      <span v-else-if="waiting" class="palette-none">Looking…</span>
      <span v-else-if="!picks.length" class="palette-none">No other {{ type ?? 'artifact' }} to point to{{ typed ? ' has that in its name' : ' yet' }}.</span>
    </span>
  </span>
</template>
