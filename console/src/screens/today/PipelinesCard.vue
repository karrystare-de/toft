<script setup lang="ts">
// The pipelines that read a table with a newer version than their last good run read, each with a
// button that opens the form to run it.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import TimedWords from '../../components/TimedWords.vue'
import { notActive, pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { visible } from '../../text'
import { timed } from '../../time'
import { openNamed } from '../artifacts/address'
import { many } from '../tasks/tasks'
import PartCard from './PartCard.vue'
import type { Part } from './parts'
import type { Behind } from './shapes'

const props = defineProps<{ level: string; part: Part<'pipelines'> }>()
const emit = defineEmits<{ run: [name: string] }>()
const FIRST = 5
const all = ref(false)
const is = computed(() => props.part.is)
const behind = computed(() => is.value?.behind ?? [])
const shown = computed(() => (all.value ? behind.value : behind.value.slice(0, FIRST)))
const TABLES = 3
function newer({ newer: tables }: Behind): string {
  const named = tables.slice(0, TABLES).map(({ table, at }) => (at ? `${visible(table)} (${timed(at)})` : visible(table)))
  const more = tables.length - named.length
  return `Newer: ${named.join(', ')}${more ? ` and ${more} more` : ''}.`
}
const first = ({ after }: Behind) => (after.length ? `Run ${after.map(visible).join(', ')} first: it writes what this one reads.` : '')
const cannot = (one: Behind) => notActive(props.level) ?? (one.last_status === 'running' ? 'It is running now' : one.problem ? visible(one.problem) : null)
</script>

<template>
  <PartCard :part="part" title="Pipelines to run again" rows="behind">
    <div v-for="one in shown" :key="one.id" class="day-row is-run" :data-row="one.id">
      <div class="row tight">
        <RouterLink class="grow mono" :to="openNamed(level, 'pipeline', one.name)">{{ visible(one.name) }}</RouterLink>
        <KeyButton in-row="run" small :unavailable="cannot(one)" @press="emit('run', one.name)">Run…<span class="hidden">: pipeline {{ visible(one.name) }}</span></KeyButton>
      </div>
      <p class="muted small"><TimedWords :text="[newer(one), first(one)].filter(Boolean).join(' ')" /></p>
    </div>
    <div v-if="behind.length > FIRST" :data-rest="all ? undefined : ''"><KeyButton alike small @press="all = !all">{{ all ? 'Show fewer' : `Show ${behind.length - FIRST} more` }}</KeyButton></div>
    <template v-if="!behind.length && part.whole">
      <p v-if="is?.total" class="muted">No table is known to be newer than what a pipeline read of it last.</p>
      <p v-else class="muted">There are no pipelines here.<template v-if="!notActive(level)"> Make the first in <RouterLink :to="pageIn(level, 'pipelines')">Pipelines</RouterLink>.</template></p>
    </template>
    <p v-if="is?.not_known" class="small">Of <RouterLink :to="asItIs(pageIn(level, 'pipelines'))">{{ many(is.not_known, 'pipeline') }}</RouterLink> nobody can say.</p>
  </PartCard>
</template>
