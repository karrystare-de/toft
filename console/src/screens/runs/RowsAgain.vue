<script setup lang="ts">
// Rows broke a rule in this run. Run history keeps none of them, so its page says how to see them:
// a check of a table is made again here, which only reads. A pipeline's page has a dry run for it,
// and a write is made again only by the code that has its rows.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn, withQuery } from '../../levels'
import { openNamed } from '../artifacts/address'
import { cannotRerun, useRerun } from './again'
import RerunRun from './RerunRun.vue'
import type { Run } from './shapes'

const props = defineProps<{ level: string; run: Run }>()
const emit = defineEmits<{ started: [id: string] }>()
const { of, busy, start, done } = useRerun()
const pipeline = computed(() => {
  const name = props.run.operation === 'pipeline.run' ? props.run.params?.name : null
  return typeof name === 'string' && name ? withQuery(openNamed(props.level, 'pipeline', name), { run: props.run.run_id }) : null
})
</script>

<template>
  <p class="small">
    Run history keeps no rows, so those that broke the rule are not here.{{ ' ' }}
    <template v-if="run.parent_run_id"><RouterLink :to="pageIn(level, 'runs', run.parent_run_id)">The run it is part of</RouterLink> says how to see them.</template>
    <RouterLink v-else-if="pipeline" :to="pipeline">A dry run on its pipeline’s page shows them</RouterLink>
    <KeyButton v-else-if="run.operation === 'dataset.check'" alike small :unavailable="run.no_rerun ?? cannotRerun({ status: run.status, parent: null }) ?? busy" @press="start(run.run_id)">Check again to see them</KeyButton>
    <template v-else>Make the call again where it was made: what it answers there has them.</template>
  </p>
  <RerunRun v-if="of" :level="level" :run-id="of" :takes="(id) => emit('started', id)" @done="done" />
</template>
