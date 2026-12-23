<script setup lang="ts">
// Tasks in Global: how many are open in each level and how many of them late. Never a title.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import type { Counts } from './tasks'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { open, in_progress, waiting, late } = await get<Counts>(inLevel(level, 'tasks', 'counts'), {}, signal)
  return `${(open + in_progress + waiting).toLocaleString('en')} open${late ? `, ${late.toLocaleString('en')} late` : ''}`
}
</script>

<template>
  <AcrossLevels title="Tasks belong to a level" :count="count" :to="(level) => pageIn(level, 'tasks')">
    <p>
      Global shows how many are open and how many are late, never their titles. Pick a level to open
      them; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
