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
  <AcrossLevels title="Queries belong to a level" :count="count" :to="(level) => pageIn(level, 'scratch')">
    <p>
      Each level has a Scratch page and queries of its own. Global shows how many queries each one
      holds, never their names; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
