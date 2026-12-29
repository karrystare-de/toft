<script setup lang="ts">
// The Review queue in Global: how many things wait in each level, never which.
import { get, inLevel } from '../../api'
import { notActive, pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { number } from '../../text'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { waiting } = await get<{ waiting: number }>(inLevel(level, 'review-queue', 'counts'), {}, signal)
  return `${waiting ? `${number(waiting)} to look at` : 'nothing left'}${notActive(level) ? ' · archived' : ''}`
}
</script>

<template>
  <AcrossLevels title="Each level has its own queue" :count="count" :to="(level) => pageIn(level, 'review-queue')">
    <p>Global shows how many wait in each, never what they are. Pick a level to put its things in order.</p>
  </AcrossLevels>
</template>
