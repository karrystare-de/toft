<script setup lang="ts">
// A table's columns, and what a summary found in them: a job reads the whole table for it, and only
// when it is asked for. A summary is of the version it read, and shows that version's columns.
import { computed, ref, useTemplateRef } from 'vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { followLost } from '../../focus'
import { useKey } from '../../keys'
import { visible } from '../../text'
import { startedAt } from '../../time'
import JobCard from './JobCard.vue'
import { type OneJob, isAnother } from './jobs'
import type { Summary, Table } from './shapes'
import { many, number } from './words'

const props = defineProps<{ level: string; table: Table; job: OneJob }>()
const { now, kept, running, cannot, start } = props.job
const WIDE = 20 // columns: more of them have a filter, and are a list of names until there is a summary
const MOST = 500 // shown at once

const summary = computed(() => (now.value?.status === 'success' || now.value?.status === 'partial' ? now.value.columns : null))
const older = computed(() => summary.value && (now.value?.version !== props.table.version || isAnother(kept.value, props.table.at)))
interface Line { name: string; type: string; found: Summary | null }
const all = computed((): Line[] => {
  const types = new Map(props.table.columns.map(({ name, type }) => [name, type]))
  return summary.value
    ? summary.value.map((found) => ({ name: found.name, type: (older.value ? undefined : types.get(found.name)) ?? found.type, found }))
    : props.table.columns.map((column) => ({ ...column, found: null }))
})
const isWide = computed(() => all.value.length > WIDE)
const text = ref('')
const textBox = useTemplateRef('textBox')
useKey(() => (isWide.value ? 'Alt+Q' : undefined), () => textBox.value?.focus())
function clear(): void {
  text.value = ''
  textBox.value?.focus()
}
const fit = computed(() => {
  const word = isWide.value ? text.value.trim().toLowerCase() : ''
  return word ? all.value.filter(({ name, type }) => `${name} ${type}`.toLowerCase().includes(word)) : all.value
})
const lines = computed(() => fit.value.slice(0, MOST))
const nothing = 'null' // of a column with no value at all
function nulls({ nulls: some, rows }: Summary): string {
  if (!some) return '0'
  const share = (100 * some) / rows
  return `${number(some)} (${share < 0.1 ? '<0.1' : share.toFixed(1)}%)`
}
const press = () => start(String(props.table.version), props.table.at)
const button = useTemplateRef('button')
followLost(running, () => button.value)
</script>

<template>
  <div class="stack">
    <div class="row">
      <label v-if="isWide" class="field short">
        <ShapeIcon shape="search" />
        <input ref="textBox" v-model="text" type="search" aria-label="Filter columns" maxlength="200" autocomplete="one-time-code" form="nowhere" :placeholder="`Filter ${number(all.length)} columns`">
        <KeyHint keys="Alt+Q" />
      </label>
      <span class="muted small grow">
        <template v-if="summary">
          Read {{ startedAt(kept?.at) }} from version {{ now?.version }}.
          <template v-if="older"><b>{{ now?.version === table.version ? 'The table has other rows now.' : `The table is at version ${table.version} now.` }}</b> </template>
          Shown here only: run history keeps no values.
        </template>
        <template v-else-if="running">A summary of each column is on its way.</template>
        <template v-else>A summary adds nulls, distinct values, smallest and largest. A job reads the whole table for it.</template>
      </span>
      <KeyButton ref="button" keys="Alt+S" :unavailable="running ? 'A job reads the table for it now' : cannot && visible(cannot)" @press="press">{{ summary ? 'Summarize again' : 'Summarize columns' }}</KeyButton>
    </div>
    <JobCard :level="level" :job="job" :does="`reads version ${table.version}`" />
    <EmptyState v-if="!fit.length && text" :title="`No column has “${visible(text)}” in its name or type`">
      <KeyButton keys="Alt+X" @press="clear">Show them all</KeyButton>
    </EmptyState>
    <div v-else-if="summary" class="scroll">
      <table class="summary" aria-label="Columns">
        <thead><tr><th scope="col">Column</th><th scope="col">Type</th><th scope="col" class="amount">Nulls</th><th scope="col" class="amount">Distinct, about</th><th scope="col">Smallest</th><th scope="col">Largest</th></tr></thead>
        <tbody>
          <tr v-for="({ name, type, found }, at) in lines" :key="at">
            <th scope="row" class="mono">{{ visible(name) }}</th><td class="mono muted">{{ visible(type) }}</td>
            <template v-if="found">
              <td class="amount">{{ nulls(found) }}</td><td class="amount">{{ number(found.distinct) }}</td>
              <td class="mono" :class="{ muted: found.min === null }"><div>{{ found.min === null ? nothing : visible(found.min) }}</div></td>
              <td class="mono" :class="{ muted: found.max === null }"><div>{{ found.max === null ? nothing : visible(found.max) }}</div></td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
    <ul v-else-if="isWide" class="column-names" aria-label="Columns">
      <li v-for="({ name, type }, at) in lines" :key="at" class="mono"><b>{{ visible(name) }}</b> <span class="muted small">{{ visible(type) }}</span></li>
    </ul>
    <table v-else class="column-types" aria-label="Columns">
      <thead><tr><th scope="col">Column</th><th scope="col">Type</th></tr></thead>
      <tbody><tr v-for="({ name, type }, at) in lines" :key="at"><th scope="row" class="mono">{{ visible(name) }}</th><td class="mono muted">{{ visible(type) }}</td></tr></tbody>
    </table>
    <p v-if="fit.length > MOST" class="muted small">The first {{ number(MOST) }} of {{ number(fit.length) }}: a filter finds the others.</p>
    <p v-if="table.more_columns" class="small"><b>{{ many(table.more_columns, 'more column') }} are not on this page:</b> s.dataset.show in a notebook has them all.</p>
  </div>
</template>
