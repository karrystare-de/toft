<script setup lang="ts">
// Pipelines in Global: how many each level has of its own, and of how many the last run failed.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many, number } from '../lakes/words'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { pipelines, failed } = await get<{ pipelines: number; failed: number }>(inLevel(level, 'pipelines', 'count'), {}, signal)
  return `${many(pipelines, 'pipeline')}${failed ? ` · ${number(failed)} failed` : ''}`
}
</script>

<template>
  <AcrossLevels title="Pipelines belong to a level" :count="count" :to="(level) => pageIn(level, 'pipelines')">
    <p>
      Global shows how many pipelines each level holds, and how many failed the last time they ran,
      never their names. Pick a level to see their steps and to run them; Personal’s show in every
      tenant, read-only.
    </p>
  </AcrossLevels>
</template>
