<script setup lang="ts">
// The two halves of screen 28, each with how many it has. A page gives the number it knows; the
// other is asked for.
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { countOf, type Counts } from './counts'
import type { Session } from './shapes'

const props = defineProps<{ level: string; runs?: number | null; sessions?: number | null }>()
const found = shallowRef<{ runs?: number; sessions?: number }>({})
useKept('tabs', found)
usePoll({
  ask: async (signal) => {
    const [counts, open] = await Promise.all([
      props.runs === undefined ? get<Counts>(inLevel(props.level, 'runs', 'counts'), {}, signal) : null,
      props.sessions === undefined
        ? get<{ sessions: Session[] }>(inLevel(props.level, 'sessions'), {}, signal) : null,
    ])
    return { runs: counts ? countOf(counts.counts, 'total') : undefined, sessions: open?.sessions.length }
  },
  got: (answer) => { found.value = answer },
  every: () => 5000,
  key: () => `${props.runs === undefined} ${props.sessions === undefined}`,
})
</script>

<template>
  <div class="tabs">
    <RouterLink :to="`/l/${encodeURIComponent(level)}/runs`">Runs <span class="count">{{ runs ?? found.runs ?? '' }}</span></RouterLink>
    <RouterLink :to="`/l/${encodeURIComponent(level)}/sessions`">Open sessions <span class="count">{{ sessions ?? found.sessions ?? '' }}</span></RouterLink>
  </div>
</template>
