<script setup lang="ts">
// Every run of a pipeline, live, past and dry, each with the way to its steps and to its own page.
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import EmptyState from '../../components/EmptyState.vue'
import StatusPill from '../../components/StatusPill.vue'
import { pageIn } from '../../levels'
import { fileName, visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { openedBy } from '../runs/filters'
import type { Run } from './shapes'
import { isRunning, resultOf, tookOf } from './words'

defineProps<{
  level: string
  levelName: string
  /** The level whose history has the runs: Personal, of a pipeline of Personal's. */
  runsIn: string
  runs: readonly Run[]
  more: boolean
}>()
const emit = defineEmits<{ show: [run: string]; older: [] }>()
const from = ({ opened_by: opener, notebook }: Run) =>
  (opener ? `from ${openedBy(opener)}${opener === 'notebook' && notebook ? `, ${fileName(notebook)}` : ''}` : '')
</script>

<template>
  <div class="stack">
    <template v-if="runs.length">
      <div class="scroll">
        <table class="pipeline-runs" aria-label="Runs">
          <thead><tr><th scope="col">Status</th><th scope="col">Started</th><th scope="col">Took</th><th scope="col">Revision</th><th scope="col">Result</th><th scope="col">Run</th></tr></thead>
          <tbody>
            <tr v-for="run in runs" :key="run.run_id">
              <td><StatusPill :status="run.status" /><div v-if="run.dry_run" class="muted small">dry run</div></td>
              <td>
                <KeyButton alike look="head" @press="emit('show', run.run_id)"><span :title="wholeMoment(run.started_at)">{{ startedAt(run.started_at) }}</span></KeyButton>
                <div class="muted small">{{ visible(from(run)) }}</div>
              </td>
              <td>{{ isRunning(run) ? 'running' : visible(tookOf(run)) || '–' }}</td>
              <td>{{ run.rev === null ? '–' : `rev ${run.rev}` }}</td>
              <td class="small" :class="{ 'says-failed': resultOf(run).failed }">{{ visible(resultOf(run).text) }}</td>
              <td><RouterLink v-if="run.run_id" class="mono small" :to="pageIn(runsIn, 'runs', run.run_id)">{{ run.run_id }}</RouterLink></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="more" class="row"><KeyButton keys="Alt+L" @press="emit('older')">Older runs</KeyButton></div>
      <p class="muted small">Pick a start time to draw its steps. The run id opens it on Runs and jobs. Dry runs are listed too: they wrote nothing, and run history has neither their steps nor their rows.</p>
    </template>
    <EmptyState v-else :title="`It has never run in ${levelName}`"><span>Start with a dry run: it reads the first rows of each source, and writes nothing.</span></EmptyState>
  </div>
</template>
