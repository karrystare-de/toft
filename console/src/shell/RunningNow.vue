<script setup lang="ts">
// How many runs are running in the level, always in sight.
import { computed, onBeforeUnmount } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../api'
import { labelOf } from '../levels'
import { usePoll } from '../poll'
import { countOf, type Counts } from '../screens/runs/counts'
import { visible } from '../text'
import { running } from './running'

const props = defineProps<{ level: string }>()
running.value = null
onBeforeUnmount(() => { running.value = null })
const { failure } = usePoll<Counts>({
  ask: (signal) => get(inLevel(props.level, 'runs', 'counts'), { status: 'running' }, signal),
  got: ({ counts }) => { running.value = countOf(counts, 'total') },
  every: () => 5000,
})
const said = computed(() => {
  const where = visible(labelOf(props.level))
  if (failure.value) return `${where} does not say what runs`
  if (running.value === null) return `Asking what runs in ${where}`
  return `${running.value || 'Nothing'} running in ${where}`
})
</script>

<template>
  <RouterLink class="running" :to="`/l/${encodeURIComponent(level)}/runs?status=running`">
    <span class="dot" :class="{ on: running && !failure }" />{{ said }}
  </RouterLink>
</template>
