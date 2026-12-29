<script setup lang="ts">
// Lakes in Global: how many lakes and tables each level has of its own.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many } from '../../text'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { lakes, tables } = await get<{ lakes: number; tables: number }>(inLevel(level, 'lakes', 'count'), {}, signal)
  return `${many(lakes, 'lake')} · ${many(tables, 'table')}`
}
</script>

<template>
  <AcrossLevels title="Lakes belong to a level" :count="count" :to="(level) => pageIn(level, 'lakes')">
    <p>
      Global shows how many lakes and tables each level holds, never their names. Pick a level to
      open them; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
