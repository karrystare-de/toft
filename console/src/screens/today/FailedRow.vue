<script setup lang="ts">
// A run that failed, in the card: what it was, why, and which run of the same call went well since.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { notActive, pageIn } from '../../levels'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import type { Failed } from './shapes'

const props = defineProps<{
  level: string; run: Failed
  /** Why it can't be said to be seen now. */
  making: string | null
  /** Why none can be run again now. */
  busy: string | null
  /** Why nothing can be noted in the log. */
  noLog: string | null
}>()
const emit = defineEmits<{ again: []; note: [text: string]; seen: [] }>()
const name = computed(() => `${props.run.operation}${props.run.about ? ` ${props.run.about}` : ''}`)
</script>

<template>
  <div class="day-row is-run" :class="{ 'is-well': run.ran_well_run }" :data-row="run.run_id">
    <div class="row tight">
      <StatusDot :status="run.status" />
      <RouterLink class="grow plain strong" :to="pageIn(level, 'runs', run.run_id)">{{ visible(name) }}</RouterLink>
      <span v-if="run.dry_run" class="pill is-dry_run">dry run</span>
      <TimeOf class="muted small" :at="run.ended_at ?? run.started_at" />
    </div>
    <p v-if="run.ran_well_run" class="small">Ran well since, <RouterLink :to="pageIn(level, 'runs', run.ran_well_run)"><TimeOf :at="run.ran_well_at" /></RouterLink>.</p>
    <p v-if="run.error" class="day-why small"><SaidWords :text="run.error" /></p>
    <div class="row tight">
      <KeyButton in-row="run" small :unavailable="busy" @press="emit('again')">Re-run<span class="hidden">: {{ visible(name) }}</span></KeyButton>
      <KeyButton alike small :unavailable="noLog" @press="emit('note', `${name} ${statusLabel(run.status)}: `)">Note in log<span class="hidden">: {{ visible(name) }}</span></KeyButton>
      <KeyButton alike small :unavailable="notActive(level) ?? making" @press="emit('seen')">Seen<span class="hidden">: {{ visible(name) }}</span></KeyButton>
    </div>
  </div>
</template>
