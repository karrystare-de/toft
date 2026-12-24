<script setup lang="ts">
// Projects in Global: how many each level has, and of how many the last tests failed.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many, number } from '../lakes/words'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { projects, failing } = await get<{ projects: number; failing: number }>(inLevel(level, 'projects', 'count'), {}, signal)
  return `${many(projects, 'project')}${failing ? ` · ${number(failing)} failing` : ''}`
}
</script>

<template>
  <AcrossLevels title="Projects belong to a level" :count="count" :to="(level) => pageIn(level, 'projects')">
    <p>Global shows how many projects each level holds, and of how many the last tests failed, never their names or files. Pick a level to open them.</p>
  </AcrossLevels>
</template>
