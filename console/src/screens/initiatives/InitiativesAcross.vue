<script setup lang="ts">
// Initiatives in Global: how many are active and paused in each level. Never a name or a goal.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { number } from '../../text'
import type { Counts } from './initiatives'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { active, paused } = await get<Counts>(inLevel(level, 'initiatives', 'counts'), {}, signal)
  return `${number(active)} active${paused ? `, ${number(paused)} paused` : ''}`
}
</script>

<template>
  <AcrossLevels title="Initiatives belong to a level" :count="count" :to="(level) => pageIn(level, 'initiatives')">
    <p>
      Global shows how many there are, never their names or goals. Pick a level to open them;
      Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
