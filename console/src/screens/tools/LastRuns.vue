<script setup lang="ts">
// The last runs of one operation, with what each was about. They are rare beside a look at this
// page: it asks as it opens and is shown again, after a run of the page (`now`), and while one runs.
import { shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import StatusDot from '../../components/StatusDot.vue'
import { followLost } from '../../focus'
import { labelOf, pageIn } from '../../levels'
import { filteredBy } from '../../looking'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import type { RunPage, RunRow } from '../runs/shapes'

const props = defineProps<{ level: string; operation: string }>()
const SHOWN = 5
const runs = shallowRef<RunRow[] | null>(null)
useKept('last runs', runs)
const { now } = usePoll<RunPage>({
  ask: (signal) => get(inLevel(props.level, 'runs'), { operation: props.operation, exact: true, all: true }, signal),
  got: (answer) => { runs.value = answer.runs.slice(0, SHOWN) },
  every: () => (runs.value?.some(({ status }) => status === 'running') ? 5000 : null),
  whenShown: true,
})
defineExpose({ now })
const box = useTemplateRef('box')
followLost(runs, () => box.value?.querySelector('a')) // a newer one took its place
</script>

<template>
  <section ref="box" class="card" aria-label="Its last runs">
    <h2>Its last runs</h2>
    <ul v-if="runs?.length" class="recent">
      <li v-for="run in runs" :key="run.run_id">
        <span class="named"><StatusDot :status="run.status" /><RouterLink :to="pageIn(level, 'runs', run.run_id)" :title="wholeMoment(run.started_at)">{{ startedAt(run.started_at) }}</RouterLink></span>
        <span v-if="run.about" class="muted small">{{ visible(run.about) }}</span>
      </li>
    </ul>
    <span v-else-if="runs" class="muted">It has not run in {{ visible(labelOf(level)) }} yet.</span>
    <RouterLink v-if="runs?.length" class="small" :to="filteredBy(pageIn(level, 'runs'), { children: 'all' }, { text: operation })">All its runs</RouterLink>
  </section>
</template>
