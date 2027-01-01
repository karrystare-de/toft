<script setup lang="ts">
// The pipelines that use a table or a query, each with its steps, on the page of that one, the saved
// queries that read it, and the tables whose contract looks at it. It never says "none" before that is
// known, nor of one that toft can't read.
import { computed, nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { number, visible } from '../../text'
import { openNamed } from '../artifacts/address'
import type { UsedBy, Uses } from './uses'

const props = defineProps<{ level: string; what: 'table' | 'query'; uses: Uses | null; failed: boolean; none: string }>()

const FIRST = 8 // that show before the rest is asked for
const all = ref(false)
const steps = (names: readonly string[]) => `${names.length === 1 ? 'step' : 'steps'} ${names.join(', ')}`
const how = ({ reads, writes, through }: UsedBy) => [
  reads.length ? `${props.what === 'query' ? 'runs' : 'reads'} it in ${steps(reads)}` : '',
  writes.length ? `writes it in ${steps(writes)}` : '',
  ...through.map((one) => `writes ${one.table}, whose contract looks at it, in ${steps(one.steps)}`),
].filter(Boolean).join(', ')
const lines = computed(() => [
  ...(props.uses?.pipelines ?? []).map((one) => ({ name: one.name, how: how(one) })),
  ...(props.uses?.may ?? []).map(({ name }) => ({ name, how: 'may use it: toft can’t tell' })),
])
const UNSURE = {
  by_value: 'may read it: it gives a function a text or a bind that may name any table',
  no_text: 'may read it: its file is missing or was changed by hand',
}
const queries = computed(() => (props.uses?.queries ?? []).map(({ name, unsure }) => ({ name, how: unsure ? UNSURE[unsure] : 'reads it' })))
const contracts = computed(() => (props.uses?.contracts ?? []).map(({ table, readable }) => ({
  table, how: readable ? 'its contract looks at it: a write there is refused once it is gone, unless the rule only warns' : 'its contract may look at it: toft can’t read that',
})))
const shown = computed(() => (all.value || lines.value.length <= FIRST ? lines.value : lines.value.slice(0, FIRST)))
const list = useTemplateRef('list')
/** The button goes: the reader goes on at the first of those that came. */
function showAll(): void {
  all.value = true
  void nextTick(() => list.value?.querySelectorAll('a')[FIRST]?.focus())
}
</script>

<template>
  <ul v-if="lines.length" ref="list" class="linked-to used-in" :aria-label="`Pipelines that use this ${what}`">
    <li v-for="line in shown" :key="line.name">
      <RouterLink class="mono" :to="pageIn(level, 'pipelines', line.name)">{{ visible(line.name) }}</RouterLink>
      <span class="muted small">{{ ` ${visible(line.how)}` }}</span>
    </li>
  </ul>
  <div v-if="shown.length < lines.length"><KeyButton alike small @press="showAll">Show all {{ number(lines.length) }} pipelines</KeyButton></div>
  <p v-if="!lines.length" class="muted small">{{ uses ? none : failed ? 'Which pipelines use it is not known: the console could not look.' : 'Looking for the pipelines that use it…' }}</p>
  <ul v-if="queries.length" class="linked-to" :aria-label="`Saved queries that read this ${what}`">
    <li v-for="line in queries" :key="line.name">
      <RouterLink class="mono" :to="openNamed(level, 'query', line.name)">{{ visible(line.name) }}</RouterLink>
      <span class="muted small">{{ ` ${line.how}` }}</span>
    </li>
  </ul>
  <p v-if="uses && !uses.queries" class="muted small">Whether a saved query reads it is not known here.</p>
  <ul v-if="contracts.length" class="linked-to" :aria-label="`Tables whose contract looks at this ${what}`">
    <li v-for="line in contracts" :key="line.table">
      <RouterLink class="mono" :to="openNamed(level, 'lake_table', line.table)">{{ visible(line.table) }}</RouterLink>
      <span class="muted small">{{ ` ${line.how}` }}</span>
    </li>
  </ul>
  <p v-if="uses && !uses.contracts" class="muted small">Whether the contract of another table looks at it is not known here.</p>
</template>
