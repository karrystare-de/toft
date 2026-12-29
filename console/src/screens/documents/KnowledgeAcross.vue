<script setup lang="ts">
// The knowledge base in Global: there is none, only each level's own.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many } from '../../text'
import { countIn } from '../artifacts/filters'
import type { ArtifactCount } from '../artifacts/shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(level, 'artifacts', 'counts'), { type: 'document' }, signal)
  const total = countIn(counts, 'total')
  return many(total, 'document')
}
</script>

<template>
  <AcrossLevels title="The knowledge base belongs to a level" :count="count" :to="(level) => pageIn(level, 'knowledge')">
    <p>
      Global shows no documents. Pick a level to browse and write there; Personal’s show in every
      tenant, read-only.
    </p>
  </AcrossLevels>
</template>
