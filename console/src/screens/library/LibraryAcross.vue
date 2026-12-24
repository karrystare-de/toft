<script setup lang="ts">
// The library in Global: a count of each level, and never the name of a file.
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { countIn } from '../artifacts/filters'
import { askCounts } from '../artifacts/ready'

async function count(level: string, signal: AbortSignal): Promise<string> {
  const files = countIn(await askCounts(level, { type: 'library_file' }, signal), 'total')
  return files ? `${files} file${files === 1 ? '' : 's'}` : 'no files yet'
}
</script>

<template>
  <AcrossLevels title="The library belongs to a level" :count="count" :to="(level) => pageIn(level, 'library')">
    <p>
      Global shows counts only, never the name of a file. Pick a level to find and add files there;
      Personal’s show in every tenant, read-only.
    </p>
  </AcrossLevels>
</template>
