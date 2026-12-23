<script setup lang="ts">
// Queries in Global: how many each level has of its own.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { queries } = await get<{ queries: number }>(inLevel(level, 'queries', 'count'), {}, signal)
  return `${queries} ${queries === 1 ? 'query' : 'queries'}`
}
</script>

<template>
  <AcrossLevels title="Queries belong to a level" :count="count" :to="(level) => pageIn(level, 'queries')">
    <p>
      Global shows how many queries each level holds, never their names. Pick a level to read and
      run them; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
