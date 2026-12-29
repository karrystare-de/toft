<script setup lang="ts">
// Tasks in Global: how many are open in each level, and how many of them late or to chase. Never a title.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { number } from '../../text'
import type { Counts } from './tasks'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { open, in_progress, waiting, late, to_chase: chase } = await get<Counts>(inLevel(level, 'tasks', 'counts'), {}, signal)
  const all = { open: open + in_progress + waiting, late, 'to chase': chase }
  return Object.entries(all).filter(([word, n]) => n || word === 'open').map(([word, n]) => `${number(n)} ${word}`).join(', ')
}
</script>

<template>
  <AcrossLevels title="Tasks belong to a level" :count="count" :to="(level) => pageIn(level, 'tasks')">
    <p>
      Global shows how many are open, late and to chase, never their titles. Pick a level to open
      them; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
