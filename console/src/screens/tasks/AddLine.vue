<script setup lang="ts">
// A line that adds a task. A day, a priority and tags at its end are read by the server while one
// types (`reading.ts`), and show as chips.
import { computed, onMounted, ref, useTemplateRef } from 'vue'
import { inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { focusedNow } from '../../keys'
import { useUnsent } from '../../unsent'
import ReadChips from './ReadChips.vue'
import { useReading } from './reading'
import { type LineRead, type Read, saidOfRead, type Typed } from './tasks'

const props = defineProps<{
  level: string; label: string; placeholder: string; today: string
  add: (line: Typed) => Promise<boolean>
}>()
const MOST = 400 // characters: a title takes 200, and its words at the end come on top

const { text: typed, refused } = useUnsent(props.label, () => changed())
const keep = ref<string[]>([])
const { said: answer, read, changed, putBack: put, forget } = useReading(() => typed.value, keep, (line, kept) =>
  post<LineRead>(inLevel(props.level, 'tasks', 'line'), { line, keep: kept }))
const said = computed(() => read.value.map((one) => saidOfRead(one, props.today)).join(', '))
const field = useTemplateRef('field')
function putBack(one: Read): void {
  field.value?.focus() // its cursor is where it was
  put(one)
}
/** Several can be typed one after the other: the field is free at once, and a line that was
 * refused comes back to it. */
async function send(): Promise<void> {
  field.value?.focus()
  const [line, kept, on] = [typed.value.trim(), keep.value, answer.value?.read_on]
  if (!line) return
  forget()
  typed.value = ''
  keep.value = []
  if (await props.add({ line, keep: kept, read_on: on })) return
  keep.value = [...kept, ...keep.value]
  refused(line)
}
onMounted(() => { if (typed.value) changed() })
defineExpose({ field })
</script>

<template>
  <div class="stack add-task">
    <div class="row">
      <input ref="field" v-model="typed" type="text" class="line grow" :aria-label="label" :placeholder="placeholder" :maxlength="MOST" autocomplete="one-time-code" form="nowhere" @input="changed" @keydown.enter.prevent="send">
      <KeyButton act="confirm" :key-when="() => field === focusedNow()" @press="send">Add</KeyButton>
    </div>
    <div class="row tight read-off">
      <span class="muted small">{{ read.length ? 'Read:' : 'A day, !high and #tags at the end of the line are read.' }}</span>
      <span class="hidden" role="status">{{ said }}</span>
      <ReadChips :read="read" :today="today" @back="putBack" />
    </div>
  </div>
</template>
