<script setup lang="ts">
// The daily log in Global: there is none, only each level's own.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import type { Day } from './shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { id, status } = await get<Day>(inLevel(level, 'daily'), {}, signal)
  return id && status !== 'trashed' ? 'today’s log is started' : 'no log for today yet'
}
</script>

<template>
  <AcrossLevels title="Each level has its own daily log" :count="count" :to="(level) => pageIn(level, 'daily')">
    <p>Global has none. Pick a level to write in its log of today.</p>
  </AcrossLevels>
</template>
