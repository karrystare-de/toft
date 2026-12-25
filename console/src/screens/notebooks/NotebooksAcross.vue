<script setup lang="ts">
// Notebooks in Global: there are none. Whether a JupyterLab runs for each level, and the way there.
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { startedAt } from '../../time'
import type { State } from './shapes'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const { server } = await get<State>(inLevel(level, 'notebooks'), {}, signal)
  return server ? `running since ${startedAt(server.since)}` : 'not running'
}
</script>

<template>
  <AcrossLevels title="Notebooks run in one level" :count="count" :to="(level) => pageIn(level, 'notebooks')">
    <p>
      JupyterLab opens a level’s notebooks scope, and its kernels are locked to that level. Pick one
      to open it: that starts its JupyterLab when it is not running.
    </p>
  </AcrossLevels>
</template>
