<script setup lang="ts">
// The Inbox in Global: how many wait in each level, never which.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { number } from '../../text'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { waiting } = await get<{ waiting: number }>(inLevel(level, 'inbox', 'counts'), {}, signal)
  return waiting ? `${number(waiting)} unsorted` : 'nothing to sort'
}
</script>

<template>
  <AcrossLevels title="Each level has its own Inbox" :count="count" :to="(level) => pageIn(level, 'inbox')">
    <p>Global shows how many captures wait in each, never what they say. What you capture in Global goes to Personal’s.</p>
  </AcrossLevels>
</template>
