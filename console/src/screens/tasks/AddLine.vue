<script setup lang="ts">
// A line that adds a task. A day, a priority and tags at its end are read by the server, which this
// asks while one types: what it read shows as chips, and one press puts it back into the title. The
// line itself is never changed, so the cursor stays where it is.
import { onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { visible } from '../../text'
import { type LineRead, type Read, saidOfRead } from './tasks'

const props = defineProps<{
  level: string; label: string; placeholder: string; today: string
  /** Add what `line` says; `keep`: words at its end that belong to the title. */
  add: (line: string, keep: string[]) => Promise<boolean>
}>()
const PAUSE = 120 // ms without a letter: then it is asked what the line says
const MOST = 400 // characters: a title takes 200, and its words at the end come on top

const typed = ref('')
const keep = ref<string[]>([])
const read = shallowRef<Read[]>([])
const field = useTemplateRef('field')
let question = 0 // what an answer is to: a late one says nothing of what was typed since
let timer: number | undefined

function forget(): void {
  clearTimeout(timer)
  question += 1
}
async function ask(): Promise<void> {
  forget()
  const mine = question
  const line = typed.value
  try {
    const answer = await post<LineRead>(inLevel(props.level, 'tasks', 'line'), { line, keep: keep.value })
    if (mine === question) read.value = answer.read
  } catch { // it is read again as it is added, and that says what is wrong
    if (mine === question) read.value = []
  }
}
function changed(): void {
  forget()
  const line = typed.value.toLowerCase()
  keep.value = keep.value.filter((words) => line.includes(words.toLowerCase())) // typed again, it is read again
  if (/\S\s+\S/.test(line)) timer = window.setTimeout(() => void ask(), PAUSE)
  else read.value = [] // one word is a title
}
function putBack({ words }: Read): void {
  keep.value = [...keep.value, words]
  read.value = read.value.filter((one) => one.words !== words)
  field.value?.focus() // its cursor is where it was
  void ask()
}
/** Several can be typed one after the other: the field is free at once, and a line that was
 * refused comes back to it. */
async function send(): Promise<void> {
  field.value?.focus()
  const [line, kept] = [typed.value.trim(), keep.value]
  if (!line) return
  forget()
  typed.value = ''
  keep.value = []
  read.value = []
  if (await props.add(line, kept)) return
  typed.value = [line, typed.value].filter(Boolean).join(' ')
  keep.value = [...kept, ...keep.value]
  changed()
}
onBeforeUnmount(forget)
defineExpose({ field })
</script>

<template>
  <div class="stack add-task">
    <div class="row">
      <input ref="field" v-model="typed" type="text" class="line grow" :aria-label="label" :placeholder="placeholder" :maxlength="MOST" autocomplete="one-time-code" form="nowhere" @input="changed" @keydown.enter.prevent="send">
      <KeyButton keys="Alt+S" @press="send">Add</KeyButton>
    </div>
    <div class="row tight read-off">
      <span class="muted small" role="status">{{ read.length ? 'Read at the line’s end:' : 'A day, !high and #tags at the end of the line are read.' }}<span v-if="read.length" class="hidden"> {{ read.map((one) => saidOfRead(one, today)).join(', ') }}</span></span>
      <KeyButton v-for="one in read" :key="one.words" alike small look="chip" :class="['read-chip', { 'is-high': one.what === 'priority' && one.value === 'high' }]" @press="putBack(one)">
        <span class="chip-name">{{ visible(saidOfRead(one, today)) }}</span><ShapeIcon shape="putBack" /><span class="hidden">: put it back into the title</span>
      </KeyButton>
    </div>
  </div>
</template>
