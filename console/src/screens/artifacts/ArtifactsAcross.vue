<script setup lang="ts">
// Artifacts in Global: how many each level holds.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { countIn } from './filters'
import type { ArtifactCount } from './shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(level, 'artifacts', 'counts'), {}, signal)
  const total = countIn(counts, 'total')
  return `${total} artifact${total === 1 ? '' : 's'}`
}
</script>

<template>
  <AcrossLevels title="Artifacts belong to a level" :count="count" :to="(level) => pageIn(level, 'artifacts')">
    <p>
      Global shows how many artifacts each level holds, never their names. Pick a level to browse
      them; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
