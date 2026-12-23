<script setup lang="ts">
// Global: no level's runs or anything else of it, only counts, and the way to each level.
import { computed } from 'vue'
import { get, inLevel } from '../api'
import { countOf, type Counts } from '../counts'
import { pageIn } from '../levels'
import { FIRST, GLOBAL, screenAt } from '../screens'
import { midnight } from '../time'
import AcrossLevels from './AcrossLevels.vue'

const props = defineProps<{ path?: string }>()
const screen = computed(() => screenAt(props.path || GLOBAL.path) ?? GLOBAL)
const there = computed(() => (screen.value === GLOBAL ? FIRST : screen.value))

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { counts } = await get<Counts>(inLevel(level, 'runs', 'counts'), { since: midnight() }, signal)
  const running = countOf(counts, 'status', 'running')
  return [
    `${countOf(counts, 'total')} runs today`,
    `${countOf(counts, 'status', 'failed')} failed`,
    ...(running ? [`${running} running`] : []),
  ].join(' · ')
}
</script>

<template>
  <AcrossLevels :title="screen === GLOBAL ? GLOBAL.label : `${there.label}: pick a level`" :count="count" :to="(level) => pageIn(level, there.path)">
    <p v-if="screen === GLOBAL">
      This screen is not built yet. Global shows counts only, never a
      tenant's runs or their params. Pick a level to see what it holds.
    </p>
    <p v-else>
      {{ there.label }} belongs to a level. Global shows counts only, never a tenant's runs or
      their params. Pick a level to go on.
    </p>
  </AcrossLevels>
</template>
