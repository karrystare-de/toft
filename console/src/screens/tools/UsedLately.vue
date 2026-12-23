<script setup lang="ts">
// The operations that ran last, each once, to open again.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import StatusDot from '../../components/StatusDot.vue'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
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
const box = useTemplateRef('box')
followLost(lately, () => box.value?.querySelector('a')) // a newer one took its place
</script>

<template>
  <div v-if="lately.length" ref="box" class="row lately">
    <span class="muted small">Used lately</span>
    <RouterLink v-for="run in lately" :key="run.operation" class="button chip" :to="pageIn(level, 'commands', run.operation)" :title="wholeMoment(run.started_at)">
      <StatusDot :status="run.status" /><span class="mono">{{ visible(run.operation) }}</span><span class="muted">{{ startedAt(run.started_at) }}</span>
    </RouterLink>
  </div>
</template>
