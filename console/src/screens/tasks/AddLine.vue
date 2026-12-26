<script setup lang="ts">
// A line that adds a task. A day, a priority and tags at its end are read by the server, which this
// asks while one types: what it read shows as chips, and one press puts it back into the title. The
// line itself is never changed, so the cursor stays where it is. What the chips say is what is saved:
// a line that was read before midnight means the same after it.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef } from 'vue'
import { inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { focusedNow } from '../../keys'
import { visible } from '../../text'
import { useUnsent } from '../../unsent'
import { type LineRead, type Read, saidOfRead, type Typed } from './tasks'

const props = defineProps<{
  level: string; label: string; placeholder: string; today: string
  add: (line: Typed) => Promise<boolean>
}>()
const PAUSE = 120 // ms without a letter: then it is asked what the line says
const MOST = 400 // characters: a title takes 200, and its words at the end come on top

const typed = useUnsent(props.label)
const keep = ref<string[]>([])
const read = shallowRef<Read[]>([])
const said = computed(() => read.value.map((one) => saidOfRead(one, props.today)).join(', '))
const field = useTemplateRef('field')
let readOn: string | undefined // the day the chips are of; none while nothing is read
let asked: string | null = null // the line that they, or the answer to come, are of
let question = 0 // what an answer is to: a late one says nothing of what was typed since
let timer: number | undefined

/** An answer to come is of no use any more, nor are the chips. */
function forget(): void {
  stop()
  read.value = []
  readOn = undefined
}
function stop(): void {
  clearTimeout(timer)
  question += 1
  asked = null
}
async function ask(): Promise<void> {
  stop()
  const mine = question
  asked = typed.value.trim()
  try {
    const answer = await post<LineRead>(inLevel(props.level, 'tasks', 'line'), { line: asked, keep: keep.value })
    if (mine === question) [read.value, readOn] = [answer.read, answer.read_on]
  } catch { // it is read again as it is added, and that says what is wrong
    if (mine === question) forget()
  }
}
/** `text` as it is compared: the server writes a letter and its marks as one, and which space or
 * comma is between two words says nothing. A space at both ends, so that no part of a word counts. */
const asWords = (text: string) => ` ${text.normalize('NFC').toLowerCase().replace(/[\s,;.]+/g, ' ').trim()} `
function changed(): void {
  const line = typed.value.trim()
  if (line === asked) return // a space more at its end
  forget()
  keep.value = keep.value.filter((words) => asWords(line).includes(asWords(words))) // typed again, it is read again
  if (/\s/.test(line)) timer = window.setTimeout(() => void ask(), PAUSE) // one word is a title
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
  const [line, kept, on] = [typed.value.trim(), keep.value, readOn]
  if (!line) return
  forget()
  typed.value = ''
  keep.value = []
  if (await props.add({ line, keep: kept, read_on: on })) return
  typed.value = [line, typed.value].filter(Boolean).join(' ')
  keep.value = [...kept, ...keep.value]
  changed()
}
onMounted(() => { if (typed.value) changed() })
onBeforeUnmount(stop)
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
      <KeyButton v-for="one in read" :key="one.words" alike small look="chip" :class="['read-chip', { 'is-high': one.what === 'priority' && one.value === 'high', 'is-tag': one.what === 'tag' }]" @press="putBack(one)">
        <span class="chip-name">{{ visible(saidOfRead(one, today)) }}</span><ShapeIcon shape="putBack" /><span class="hidden">: put it back into the title</span>
      </KeyButton>
    </div>
  </div>
</template>
