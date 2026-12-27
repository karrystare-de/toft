<script setup lang="ts">
// A field for each bind of the SQL that would run: how its value is typed, and the value. The values
// are in the page's memory only (`given.ts`).
import { ref, useId, watch } from 'vue'
import type { Issue } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import { plus } from '../../days'
import { bindIn } from '../../editor/sqlwords'
import { midnight } from '../../time'
import { type BindKind, isGiven, KINDS, NOT_GIVEN, type Sent, sent, type Typed } from './binds'
import { fieldsFor, givenOf } from './given'

const props = defineProps<{
  level: string
  /** Whose runs they are given to: a query's id, or `scratch`. */
  query: string
  engine: string
  binds: string[]
  /** What the server said of a value. */
  problems: { field: string; message: string; hint: string }[]
}>()
/** A value is typed in another way now. */
const emit = defineEmits<{ kind: [] }>()
const id = useId()
const typed = givenOf(props.level, props.query, null).values
watch(() => props.binds, (names) => fieldsFor(props.level, props.query, names), { immediate: true })

const tried = ref(false)
const problem = (name: string): Pick<Issue, 'message' | 'hint'> | undefined =>
  tried.value && !isGiven(typed[name] as Typed) ? NOT_GIVEN : props.problems.find(({ field }) => field === name)
function setKind(name: string, kind: string): void {
  const now = typed[name]
  if (!now) return
  now.kind = kind as BindKind
  if (kind === 'yes_no') now.value = 'true'
  else if (kind === 'date' && !/^\d{4}-\d\d-\d\d$/.test(now.value)) now.value = ''
  emit('kind')
}
/** Today and the day before, on the reader's own calendar. */
const DAYS = [['Today', 0], ['Yesterday', -1]] as const

/** Each value as it is sent; none while one is missing: its field has the focus then. */
function given(): Sent[] | null {
  tried.value = true
  const missing = props.binds.find((name) => !isGiven(typed[name] as Typed))
  if (missing === undefined) return props.binds.map((name) => sent(name, typed[name] as Typed))
  document.getElementById(`${id}-${missing}`)?.focus()
  return null
}
defineExpose({ given })
</script>

<template>
  <div v-for="name in binds" :key="name" class="run-field" :class="{ wrong: problem(name) }" role="group" :aria-label="bindIn(engine, name)">
    <label :for="`${id}-${name}`" class="mono">{{ bindIn(engine, name) }}</label>
    <span class="row tight">
      <select :value="typed[name]?.kind" :aria-label="`What ${bindIn(engine, name)} is`" @change="setKind(name, ($event.target as HTMLSelectElement).value)">
        <option v-for="[kind, label] in KINDS" :key="kind" :value="kind">{{ label }}</option>
      </select>
      <select v-if="typed[name]?.kind === 'yes_no'" :id="`${id}-${name}`" v-model="typed[name].value" form="nowhere">
        <option value="true">true</option><option value="false">false</option>
      </select>
      <input
        v-else-if="typed[name] && isGiven({ kind: typed[name].kind, value: '' }) === false" :id="`${id}-${name}`" v-model="typed[name].value"
        :type="typed[name].kind === 'date' ? 'date' : 'text'" autocomplete="one-time-code" form="nowhere" spellcheck="false"
        :aria-invalid="!!problem(name)" :aria-describedby="problem(name) ? `${id}-${name}-why` : undefined"
      >
      <template v-if="typed[name]?.kind === 'date'">
        <KeyButton v-for="[day, away] in DAYS" :key="day" alike small @press="typed[name].value = plus(midnight(), away)">{{ day }}</KeyButton>
      </template>
    </span>
    <span v-if="problem(name)" :id="`${id}-${name}-why`" class="problem"><SaidWords :text="problem(name)?.message ?? ''" />. <SaidWords :text="problem(name)?.hint ?? ''" /></span>
  </div>
</template>
