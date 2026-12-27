<script setup lang="ts">
// The last runs of one operation, with what each was about, and each to be made again with a value
// changed. They are rare beside a look at this
// page: it asks as it opens and is shown again, after a run of the page (`now`), and while one runs.
import { shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { followLost } from '../../focus'
import { labelOf, pageIn } from '../../levels'
import { filteredBy } from '../../looking'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { cannotRerun, useRerun } from '../runs/again'
import RerunRun from '../runs/RerunRun.vue'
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
const { of, changes, busy, start, done } = useRerun()
const box = useTemplateRef('box')
followLost(runs, () => box.value?.querySelector('a')) // a newer one took its place
</script>

<template>
  <section ref="box" class="card" aria-label="Its last runs">
    <h2>Its last runs</h2>
    <ul v-if="runs?.length" class="recent">
      <li v-for="run in runs" :key="run.run_id">
        <span class="named"><StatusDot :status="run.status" /><RouterLink :to="pageIn(level, 'runs', run.run_id)"><TimeOf :at="run.started_at" /></RouterLink></span>
        <span v-if="run.about" class="muted small">{{ visible(run.about) }}</span>
        <KeyButton
          alike look="link" small :label="`Change and run again: ${wholeMoment(run.started_at)}${run.about ? `, ${visible(run.about)}` : ''}`"
          :unavailable="cannotRerun(run) ?? busy" @press="start(run.run_id, true)"
        >Change and run again</KeyButton>
      </li>
    </ul>
    <RerunRun v-if="of" :level="level" :run-id="of" :changed="changes" :went="now" @done="done" />
    <span v-if="runs && !runs.length" class="muted">It has not run in {{ visible(labelOf(level)) }} yet.</span>
    <RouterLink v-if="runs?.length" class="small" :to="filteredBy(pageIn(level, 'runs'), { children: 'all' }, { text: operation })">All its runs</RouterLink>
  </section>
</template>
