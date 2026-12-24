<script setup lang="ts">
// The design library in Global: how many designs each level has at each stage, and never which.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { inWords } from '../../text'
import { allOf, type Counts, many } from './shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const said = await get<Counts>(inLevel(level, 'designs', 'counts'), {}, signal)
  return [many(allOf(said), 'design'), ...said.counts.filter(({ designs }) => designs).map(({ stage, designs }) => `${designs} ${inWords(stage)}`)].join(' · ')
}
</script>

<template>
  <AcrossLevels title="A design belongs to a level" :count="count" :to="(level) => pageIn(level, 'designs')">
    <p>Global shows counts only. Pick a level to see its designs; Personal’s show in every tenant, read-only.</p>
  </AcrossLevels>
</template>
