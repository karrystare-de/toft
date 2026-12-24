<script setup lang="ts">
// What moved an initiative of late, the newest first, and the run that did it.
import { RouterLink } from 'vue-router'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { lastMoved, type Whole } from './initiatives'

const props = defineProps<{ level: string; one: Whole }>()
/** A run is on the page of its own level. */
const runAt = (id: string) => (id.startsWith('personal:') ? pageIn('personal', 'runs', id.slice(9)) : pageIn(props.level, 'runs', id))
</script>

<template>
  <section class="card rows" aria-label="What moved">
    <div class="row tight"><h2>What moved</h2><span :class="one.quiet ? 'when quiet' : 'muted'">{{ lastMoved(one) }}</span></div>
    <div v-for="(move, at) in one.moves" :key="`${move.at} ${at}`" class="move">
      <span class="muted small" :title="wholeMoment(move.at)">{{ startedAt(move.at) }}</span>
      <span>{{ visible(move.what) }}{{ ' ' }}<RouterLink v-if="move.run_id" class="small" :to="runAt(move.run_id)">Open the run</RouterLink></span>
    </div>
  </section>
</template>
