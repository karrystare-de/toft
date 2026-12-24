<script setup lang="ts">
// Promote in Global and in Personal, where nothing starts: the tenants, with how much the owner
// wrote in each.
import { get, inLevel } from '../../api'
import { pageIn, start } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { visible } from '../../text'
import { counted } from './words'

defineProps<{ level?: string }>()
async function count(level: string, signal: AbortSignal): Promise<string> {
  if (level === 'personal') return '' // nothing is promoted out of it
  const { things } = await get<{ things: number }>(inLevel(level, 'promote', 'count'), {}, signal)
  const status = start.value?.levels.find(({ name }) => name === level)?.status ?? 'active'
  return `${counted(things, 'thing')} you wrote${status === 'active' ? '' : ` · ${visible(status)}`}`
}
</script>

<template>
  <AcrossLevels title="Promote starts in a tenant" tenants :count="count" :to="(tenant) => pageIn(tenant, 'promote')">
    <p v-if="level">
      Personal is where the copies go. Pick the tenant whose work you want to take with you: a copy is
      made only after a look for what is the tenant’s, and it keeps no trace of it.
    </p>
    <p v-else>Global reads and changes nothing inside a tenant. Pick the tenant whose work you want to take with you.</p>
  </AcrossLevels>
</template>
