<script setup lang="ts">
// Global: no level's runs or anything else of it, only counts, and the way to each level.
import { computed } from 'vue'
import { get, inLevel } from '../api'
import { countOf, type Counts } from '../counts'
import { screenIn } from '../goto'
import { FIRST, screenAt } from '../screens'
import { number } from '../text'
import { midnight } from '../time'
import AcrossLevels from './AcrossLevels.vue'
import OpeningPage from './OpeningPage.vue'

const props = defineProps<{ path: string }>()
const there = computed(() => screenAt(props.path))

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { counts } = await get<Counts>(inLevel(level, 'runs', 'counts'), { since: midnight() }, signal)
  const running = countOf(counts, 'status', 'running')
  return [
    `${number(countOf(counts, 'total'))} runs today`,
    `${countOf(counts, 'status', 'failed')} failed`,
    ...(running ? [`${running} running`] : []),
  ].join(' · ')
}
</script>

<template>
  <OpeningPage v-if="!there" lost />
  <AcrossLevels v-else :title="`${there.label}: pick a level`" :count="count" :to="(level) => screenIn(level, there ?? FIRST)">
    <p>
      {{ there.label }} belongs to a level. Global shows counts only, never a tenant's runs or
      their params. Pick a level to go on.
    </p>
  </AcrossLevels>
</template>
