<script setup lang="ts">
// Tools in Global: how many presets each level keeps, never which.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { countIn } from '../artifacts/filters'
import type { ArtifactCount } from '../artifacts/shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const own = level === 'personal' ? 'personal' : 'tenant' // each is counted once: personal's show in every tenant
  const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(level, 'artifacts', 'counts'), { type: 'preset', status: 'active', level: own }, signal)
  const presets = countIn(counts, 'total')
  return presets ? `${presets} preset${presets === 1 ? '' : 's'}` : 'no presets'
}
</script>

<template>
  <AcrossLevels title="Tools run in a level" :count="count" :to="(level) => pageIn(level, 'tools')">
    <p>
      A run reads and writes the level it starts in, so pick one first. Global shows only how many
      presets each level keeps.
    </p>
  </AcrossLevels>
</template>
