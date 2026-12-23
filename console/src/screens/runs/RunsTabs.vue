<script setup lang="ts">
// The parts of screen 28, each with how many it has. A page gives the number it knows; the others
// are asked for.
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { countOf, type Counts } from '../../counts'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { PresetLine, Session } from './shapes'

const props = defineProps<{ level: string; runs?: number | null; sessions?: number | null; presets?: number | null }>()
const found = shallowRef<{ runs?: number; sessions?: number; presets?: number }>({})
useKept('tabs', found)
usePoll({
  ask: async (signal) => {
    const [counts, open, kept] = await Promise.all([
      props.runs === undefined ? get<Counts>(inLevel(props.level, 'runs', 'counts'), {}, signal) : null,
      props.sessions === undefined
        ? get<{ sessions: Session[] }>(inLevel(props.level, 'sessions'), {}, signal) : null,
      props.presets === undefined
        ? get<{ presets: PresetLine[] }>(inLevel(props.level, 'presets'), {}, signal) : null,
    ])
    return {
      runs: counts ? countOf(counts.counts, 'total') : undefined,
      sessions: open?.sessions.length,
      presets: kept?.presets.length,
    }
  },
  got: (answer) => { found.value = answer },
  every: () => 5000,
  key: () => `${props.runs === undefined} ${props.sessions === undefined} ${props.presets === undefined}`,
})
</script>

<template>
  <div class="tabs">
    <RouterLink :to="pageIn(level, 'runs')">Runs <span class="count">{{ runs ?? found.runs ?? '' }}</span></RouterLink>
    <RouterLink :to="pageIn(level, 'sessions')">Open sessions <span class="count">{{ sessions ?? found.sessions ?? '' }}</span></RouterLink>
    <RouterLink :to="pageIn(level, 'presets')">Presets <span class="count">{{ presets ?? found.presets ?? '' }}</span></RouterLink>
  </div>
</template>
