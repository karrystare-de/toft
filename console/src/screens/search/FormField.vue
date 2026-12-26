<script setup lang="ts">
// One param of a run form: its name, what it is for, what it takes, and what is wrong with it.
import { computed, onBeforeUnmount, ref, shallowRef, useId, useTemplateRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import NameOptions from '../../components/NameOptions.vue'
import SaidWords from '../../components/SaidWords.vue'
import { visible } from '../../text'
import { type Dropped, type Field, isMany, type Problem, type Value } from './form'
import HiddenInput from './HiddenInput.vue'

const props = defineProps<{
  level: string; operation: string; field: Field; problem?: Problem; given: () => Record<string, unknown>
  /** For a param to give again: why, and what is left of it. */
  dropped?: Dropped
}>()
const value = defineModel<Value>({ required: true })
const again = defineModel<string>('again', { default: '' })

const called = computed(() => props.field.label ?? props.field.name)
const id = useId()
const box = useTemplateRef('box')

/** How an empty text is typed: a field left empty is not given. The server reads it. */
const EMPTY = "''"
const isEmpty = computed(() => !props.field.secret && texts.value.some((text) => [EMPTY, '""'].includes(text.trim())))
const texts = computed(() => (Array.isArray(value.value) ? value.value : [value.value]))
/** A kept value that is one of its choices no longer: it shows until another is picked. */
const isLost = computed(() => props.field.kind === 'choice' && ![...props.field.choices, '', EMPTY].includes(String(value.value)))
const long = ref(false) // a text that takes more than one line
function set(at: number, text: string): void {
  value.value = Array.isArray(value.value) ? value.value.map((one, place) => (place === at ? text : one)) : text
}
const add = () => { value.value = [...texts.value, ''] }
const drop = (at: number) => { value.value = texts.value.filter((_, place) => place !== at) }

// a text field shows one line until its text has more: Shift+Enter makes a line, and a paste keeps its own
function newLine(event: Event, at: number): void {
  event.preventDefault()
  put(event.target as HTMLInputElement, at, '\n')
}
function pasted(event: ClipboardEvent, at: number): void {
  const text = event.clipboardData?.getData('text') ?? ''
  if (long.value || !/[\r\n]/.test(text.trimEnd())) return
  event.preventDefault()
  put(event.target as HTMLInputElement, at, text.replace(/\r\n?/g, '\n'))
}
function put(input: HTMLInputElement, at: number, text: string): void {
  const [from, to] = [input.selectionStart ?? input.value.length, input.selectionEnd ?? input.value.length]
  long.value = true
  set(at, input.value.slice(0, from) + text + input.value.slice(to))
  setTimeout(() => {
    const area = box.value?.querySelectorAll('textarea')[at]
    area?.focus()
    area?.setSelectionRange(from + text.length, from + text.length)
  })
}

// the names it takes, as the CLI's completion has them; asked for once the reader is at it
const names = shallowRef<string[]>([])
let asking: AbortController | undefined
let pause: number | undefined
function suggest(text: string, wait = 0): void {
  if (!props.field.names) return
  clearTimeout(pause)
  pause = window.setTimeout(async () => {
    asking?.abort()
    const mine = (asking = new AbortController())
    const needed = Object.fromEntries(Object.entries(props.given()).filter(([name]) => props.field.names_need.includes(name)))
    const found = await get<{ names: string[] }>(
      inLevel(props.level, 'commands', props.operation, 'names'),
      { field: props.field.name, typed: text, given: JSON.stringify(needed) }, mine.signal,
    ).catch(() => null) // a suggestion that can't be had is none: the field takes any text
    if (found && !mine.signal.aborted) names.value = found.names
  }, wait)
}
onBeforeUnmount(() => {
  clearTimeout(pause)
  asking?.abort()
})
const typing = (event: Event, at: number) => {
  const text = (event.target as HTMLInputElement).value
  set(at, text)
  suggest(text, 150)
}
const wants = computed(() => {
  if (props.dropped) return props.field.kind === 'pairs' ? 'KEY=VALUE, typed again' : 'type it again'
  if (props.field.kind === 'pairs') return 'KEY=VALUE'
  return props.field.default === null ? '' : `default: ${visible(props.field.default)}`
})
const describedBy = computed(() => [`${id}-help`, ...(props.problem ? [`${id}-problem`] : [])].join(' '))
</script>

<template>
  <div ref="box" class="param" :class="{ wrong: problem, dropped }" role="group" :aria-labelledby="`${id}-name`">
    <div class="param-name">
      <label :id="`${id}-name`" :for="`${id}-0`"><b>{{ visible(called) }}</b></label>
      <span class="muted small">{{ field.required ? 'required' : field.asked ? 'asked for' : 'optional' }}</span>
      <code class="muted">{{ visible(field.flag) }}</code>
      <span v-if="dropped" class="pill is-dropped">{{ dropped.badge }}</span>
    </div>
    <div class="param-value">
      <select v-if="field.kind === 'choice'" :id="`${id}-0`" :value="value" :aria-describedby="describedBy" :aria-invalid="!!problem" @change="value = ($event.target as HTMLSelectElement).value">
        <option value="">{{ field.default === null ? (field.required ? 'Pick one' : 'not given') : `${visible(field.default)} (default)` }}</option>
        <option v-for="choice in field.choices" :key="choice" :value="choice || EMPTY">{{ visible(choice) || 'an empty text' }}</option>
        <option v-if="isLost" :value="value">{{ visible(String(value)) }} (taken no longer)</option>
      </select>
      <label v-else-if="field.kind === 'flag'" class="check">
        <input :id="`${id}-0`" type="checkbox" :checked="value !== ''" :aria-describedby="describedBy" @change="value = ($event.target as HTMLInputElement).checked ? 'yes' : ''">on
      </label>
      <template v-else>
        <div v-for="(text, at) in texts" :key="at" class="row tight">
          <HiddenInput v-if="field.secret" :id="`${id}-${at}`" :value="text" :label="called" :described-by="describedBy" :invalid="!!problem" :placeholder="dropped && wants" @set="set(at, $event)" />
          <textarea
            v-else-if="long || text.includes('\n')" :id="`${id}-${at}`" :value="text" rows="4" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-describedby="describedBy" :aria-invalid="!!problem"
            @input="set(at, ($event.target as HTMLTextAreaElement).value)"
          />
          <input
            v-else :id="`${id}-${at}`" type="text" :value="text" autocomplete="one-time-code" form="nowhere" spellcheck="false" :placeholder="wants" :list="field.names ? `${id}-names` : undefined"
            :aria-describedby="describedBy" :aria-invalid="!!problem" :aria-label="at ? `${called}, value ${at + 1}` : undefined"
            @focus="suggest(text)" @input="typing($event, at)" @paste="pasted($event, at)" @keydown.shift.enter.exact="newLine($event, at)"
          >
          <KeyButton v-if="isMany(field) && texts.length > 1" alike small :label="`Remove value ${at + 1} of ${called}`" @press="drop(at)">×</KeyButton>
        </div>
        <NameOptions v-if="field.names" :id="`${id}-names`" :names="names" />
        <p v-if="isEmpty" class="muted small">An empty text: two quote marks stand for it.</p>
        <KeyButton v-if="isMany(field)" alike small @press="add">Another {{ field.kind === 'pairs' ? 'KEY=VALUE' : 'value' }}</KeyButton>
        <label v-if="field.confirm" class="row tight">
          <span class="muted">Again</span>
          <HiddenInput :id="`${id}-again`" :value="again" :label="`${called} again`" :described-by="describedBy" :invalid="!!problem" @set="again = $event" />
        </label>
      </template>
      <div v-if="problem" :id="`${id}-problem`" class="problem" role="alert">
        <SaidWords :text="[problem.message, problem.hint].filter(Boolean).join('. ')" />{{ ' ' }}
        <KeyButton v-if="field.required && field.kind === 'text' && !field.secret && value === ''" alike small @press="value = EMPTY">Give an empty text</KeyButton>
      </div>
      <div :id="`${id}-help`" class="muted small">
        <div v-if="dropped && !(problem && dropped.left === null)" class="why">
          {{ visible(dropped.why) }}<template v-if="dropped.left !== null && !dropped.marked">. Left of it: <code>{{ visible(dropped.left) }}</code></template>
        </div>
        {{ visible(field.help) }}
      </div>
    </div>
  </div>
</template>
