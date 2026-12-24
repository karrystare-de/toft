<script setup lang="ts">
// A job of the open notebook's session: how it goes, its run, and Cancel while it runs.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusDot from '../../components/StatusDot.vue'
import { pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import { lasted, wholeMoment } from '../../time'
import type { Job } from './shapes'

const props = defineProps<{
  level: string
  job: Job
  /** What time it is: one clock for all of them. */
  now: number
  /** Its Cancel has the key: one of them has. */
  keyed: boolean
}>()
const emit = defineEmits<{ changed: [] }>()
const operation = computed(() => visible(props.job.operation))
const running = computed(() => props.job.status === 'running')
const asking = ref(false)
async function cancel(): Promise<void> {
  asking.value = false
  const said = operation.value
  if (await attempt(() => post(inLevel(props.level, 'runs', props.job.run_id, 'cancel')))) changed(`Cancelled ${said}.`)
  emit('changed')
}
</script>

<template>
  <div class="job" :class="{ 'is-running': running }">
    <div class="row tight">
      <StatusDot :status="job.status" />
      <span class="mono strong job-name">{{ operation }}</span>
      <span class="muted small" :title="`began ${wholeMoment(job.started_at)}`">{{ visible(statusLabel(job.status)) }} · {{ lasted(job.started_at, running ? now : job.finished_at) }}</span>
    </div>
    <span v-if="job.about" class="small job-about">{{ visible(job.about) }}</span>
    <ConfirmBox v-if="asking && running" danger :title="`Cancel ${operation}?`" keep="Keep running" act="Cancel job" @keep="asking = false" @act="cancel">
      <span>Its worker is told to stop, then ended, and the run is recorded as cancelled. What it wrote before stays.</span>
    </ConfirmBox>
    <div v-else class="row tight">
      <RouterLink class="button small" :to="pageIn(level, 'runs', job.run_id)">Open the run and its log</RouterLink>
      <KeyButton v-if="running" v-bind="keyed ? { keys: 'Alt+C' } : { alike: true }" small @press="asking = true">Cancel</KeyButton>
    </div>
  </div>
</template>
