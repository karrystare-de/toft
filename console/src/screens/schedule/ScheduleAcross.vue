<script setup lang="ts">
// The schedule in Global: how many entries each level has this week. Never a title.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many } from '../tasks/tasks'

const count = async (level: string, signal: AbortSignal): Promise<string> =>
  `${many((await get<{ week: number }>(inLevel(level, 'schedule', 'counts'), {}, signal)).week, 'entry', 'entries')} this week`
</script>

<template>
  <AcrossLevels title="A schedule belongs to a level" :count="count" :to="(level) => pageIn(level, 'schedule')">
    <p>
      Global shows how many entries each has this week, never their titles. Pick a level to open its
      schedule; Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
