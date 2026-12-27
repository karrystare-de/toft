<script setup lang="ts">
// What runs in the level now: how far it is, the end of its log as it is written, and a way to cancel
// it, which asks first.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { useKey } from '../../keys'
import { pageIn, withQuery } from '../../levels'
import { inRow } from '../../rows'
import { visible } from '../../text'
import { soFar } from '../../time'
import { cancelRun } from '../runs/cancel'
import CancelBox from '../runs/CancelBox.vue'
import { usuallyTakes } from '../runs/usual'
import { many } from '../tasks/tasks'
import JobLog from './JobLog.vue'
import PartCard from './PartCard.vue'
import type { Part } from './parts'
import type { Going } from './shapes'

const props = defineProps<{ level: string; part: Part<'running'> }>()
const [FIRST, WITH_LOG] = [5, 3]
const shown = computed(() => props.part.is?.runs.slice(0, FIRST) ?? [])
const total = computed(() => props.part.is?.total ?? 0)
const called = ({ operation, about }: Going) => visible(about ? `${operation} ${about}` : operation)
/** How far it says it is: a pipeline's steps. */
function far({ progress }: Going): string {
  const { steps } = progress ?? {}
  return Array.isArray(steps) ? (steps.length ? `${many(steps.length, 'step')} done.` : 'In its first step.') : ''
}
const said = (run: Going) => [far(run), usuallyTakes(run.usually_takes ?? undefined), run.can_cancel === false && 'It runs in main: stop it where it was started.'].filter(Boolean).join(' ')

/** The run that is asked about; it asks no more once that has ended. */
const asked = ref<string | null>(null)
const cancelling = ref<string | null>(null)
async function cancel(run: string): Promise<void> {
  asked.value = null
  cancelling.value = run
  await cancelRun(props.level, run)
  await props.part.now()
  cancelling.value = null
}
const stop = inRow('stop')
useKey(() => 'stop', stop.press, stop)
</script>

<template>
  <PartCard :part="part" title="Running jobs" rows="running">
    <div v-for="(run, at) in shown" :key="run.run_id" class="day-row is-run" :data-row="run.run_id">
      <div class="row tight">
        <StatusDot status="running" />
        <RouterLink class="grow plain strong" :to="pageIn(level, 'runs', run.run_id)">{{ called(run) }}</RouterLink>
        <span class="muted small">began <TimeOf :at="run.started_at" />, for {{ soFar(run.started_at) }}</span>
        <KeyButton v-if="run.can_cancel" in-row="stop" small :unavailable="cancelling === run.run_id ? 'It is being cancelled' : null" @press="asked = run.run_id">Cancel…<span class="hidden">: {{ called(run) }}</span></KeyButton>
      </div>
      <p v-if="said(run)" class="muted small">{{ said(run) }}</p>
      <CancelBox v-if="asked === run.run_id" :of="called(run)" :job="run.runs_in !== 'main'" @keep="asked = null" @act="cancel(run.run_id)" />
      <JobLog v-if="at < WITH_LOG" :level="level" :run-id="run.run_id" />
    </div>
    <p v-if="total > shown.length" class="small" data-rest>And <RouterLink :to="withQuery(pageIn(level, 'runs'), { status: 'running' })">{{ total - shown.length }} more</RouterLink>.</p>
    <p v-if="!shown.length && part.whole" class="muted">Nothing is running. <RouterLink :to="pageIn(level, 'tools')">Tools</RouterLink> has what can be run.</p>
  </PartCard>
</template>
