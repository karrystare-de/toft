<script setup lang="ts">
// The operations that ran last, each once, to open again.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useKept } from '../../visits'
import type { RunPage, RunRow } from '../runs/shapes'
import type { Tool } from './tools'

const props = defineProps<{ level: string; tools: Tool[] }>()
const runs = shallowRef<RunRow[]>([])
useKept('lately', runs, true)
usePoll<RunPage>({
  ask: (signal) => get(inLevel(props.level, 'runs'), {}, signal),
  got: (answer) => { runs.value = answer.runs },
  every: () => 5000,
})
const SHOWN = 6
const lately = computed(() => {
  const there = new Set(props.tools.map(({ name }) => name)) // a tenant command has a run too, and no form here
  const by = new Map<string, RunRow>()
  for (const run of runs.value) if (there.has(run.operation) && !by.has(run.operation)) by.set(run.operation, run)
  return [...by.values()].slice(0, SHOWN)
})
</script>

<template>
  <div v-if="lately.length" class="row lately" data-rows="lately">
    <span class="muted small">Used lately</span>
    <RouterLink v-for="run in lately" :key="run.operation" class="button chip" :data-row="run.operation" :to="pageIn(level, 'commands', run.operation)" :title="wholeMoment(run.started_at)">
      <StatusDot :status="run.status" /><span class="mono">{{ visible(run.operation) }}</span><TimeOf class="muted" :at="run.started_at" />
    </RouterLink>
  </div>
</template>
