<script setup lang="ts">
// The runs that touched an artifact, the newest first, each opening on screen 28.
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import SaidWords from '../../components/SaidWords.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { pageIn, withQuery } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useKept } from '../../visits'
import type { RunRow } from '../runs/shapes'

const props = defineProps<{ level: string; id: string; name: string }>()
/** `deleted`: that older runs were deleted, and when, once no more of them follow. */
interface Touched { runs: RunRow[]; more: boolean; deleted: string | null }
const found = shallowRef<Touched | null>(null)
useKept('touched', found)
usePoll<Touched>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id, 'runs'), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => 5000,
  key: () => props.id,
})
</script>

<template>
  <section class="card" aria-label="Runs that touched it">
    <div class="row">
      <h2 class="grow">Runs that touched it</h2>
      <RouterLink class="small" :to="withQuery(pageIn(level, 'runs'), { artifact: id, children: 1 })">All in Runs and jobs</RouterLink>
    </div>
    <div v-if="found?.runs.length" class="scroll">
      <table aria-label="Runs that touched it">
        <thead><tr><th scope="col">Status</th><th scope="col">Operation</th><th scope="col">Started</th><th scope="col">Took</th></tr></thead>
        <tbody>
          <tr v-for="run in found.runs" :key="run.run_id">
            <td><StatusPill :status="run.status" /></td>
            <td>
              <RouterLink class="mono strong" :to="pageIn(level, 'runs', run.run_id)">{{ visible(run.operation) }}</RouterLink>
              <div v-if="run.about && run.about !== id && run.about !== name" class="muted under">{{ visible(run.about) }}</div>
            </td>
            <td><TimeOf :at="run.started_at" /></td>
            <td>{{ visible(run.duration ?? '–') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <span v-else-if="!found" class="muted">Asking for its runs…</span>
    <span v-else-if="!found.deleted" class="muted">No run of this level has touched it.</span>
    <span v-if="found?.deleted" class="muted small"><SaidWords :text="found.deleted" /></span>
    <span v-if="found?.more" class="muted small">The last {{ found.runs.length }}; the others are in Runs and jobs.</span>
  </section>
</template>
