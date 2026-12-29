<script setup lang="ts">
// Templates in Global: how many of its own each level has, and never which.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many } from '../../text'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { own } = await get<{ own: number }>(inLevel(level, 'templates', 'counts'), {}, signal)
  return own ? `${many(own, 'template')} of its own` : 'the built-in ones'
}
</script>

<template>
  <AcrossLevels title="Templates belong to a level" :count="count" :to="(level) => pageIn(level, 'templates')">
    <p>Each level keeps its own. A tenant shows Personal’s too, to read and to copy. Pick a level to see what its documents start with.</p>
  </AcrossLevels>
</template>
