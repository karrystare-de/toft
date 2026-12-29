<script setup lang="ts">
// The graph in Global: there is none, as one would show what tenants hold side by side.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { number } from '../../text'
import { countIn } from '../artifacts/filters'
import type { ArtifactCount } from '../artifacts/shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  // of every status, and none that is in the trash, as its graph draws them; and it opens no session
  // in each level, as `graph` does
  const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(level, 'artifacts', 'counts'), { status: 'all', trash: false }, signal)
  const own = countIn(counts, 'total')
  return `${number(own)} artifact${own === 1 ? '' : 's'}`
}
</script>

<template>
  <AcrossLevels title="No graph at Global" :count="count" :to="(level) => pageIn(level, 'graph')">
    <p>
      A graph would show the names of several tenants’ documents side by side, and Global shows
      counts only. Pick Personal or a tenant: a tenant’s graph has Personal’s artifacts in it too, read-only.
    </p>
  </AcrossLevels>
</template>
