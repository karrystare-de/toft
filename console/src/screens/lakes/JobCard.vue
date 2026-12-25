<script setup lang="ts">
// A job of a table while it runs, with its log as it writes it, and why it did not end well.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import WarningList from '../../components/WarningList.vue'
import { pageIn } from '../../levels'
import RunLog from '../runs/RunLog.vue'
import { useUsual } from '../runs/usual'
import type { OneJob } from './jobs'

const props = defineProps<{
  level: string
  job: OneJob
  /** What it does, for a sentence: `reads version 3`. */
  does: string
  /** Codes that say what it found, and not that it went wrong: they show with it. */
  finds?: string[]
}>()
const { now, running, refused, cancel } = props.job
const found = ({ code }: Issue) => !props.finds?.includes(code)
const run = computed(() => now.value?.run_id ?? null)
const usual = useUsual(() => props.level, () => (running.value ? run.value : null))
const errors = computed(() => (now.value?.errors ?? []).filter(found))
/** Its answer is one that failed; that it was cancelled is its error's to say. */
const cancelled = computed(() => errors.value.some(({ code }) => code === 'JOB_CANCELLED'))
const warnings = computed(() => (now.value?.warnings ?? []).filter(found))
/** Whether it takes longer than a job in a runtime that is there. */
const slow = ref(false)
let timer: number | undefined
watch(running, (on) => {
  clearTimeout(timer)
  slow.value = false
  if (on) timer = window.setTimeout(() => { slow.value = true }, 10_000)
}, { immediate: true })
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <section v-if="running" class="card" aria-label="Job">
    <div class="row">
      <StatusPill status="running" />
      <span class="grow" role="status">A job {{ does }} in a runtime. It goes on when you leave this page.</span>
      <RouterLink v-if="run" class="button small" :to="pageIn(level, 'runs', run)">Open its run</RouterLink>
      <KeyButton act="stopReading" small :unavailable="run ? null : 'It has not begun yet'" @press="cancel">Cancel</KeyButton>
    </div>
    <p v-if="usual" class="muted small">{{ usual }}</p>
    <p v-if="slow" class="muted small">The first job of its kind in a level also makes its runtime, which may take a minute.</p>
    <RunLog v-if="run" :key="run" :level="level" :run-id="run" running />
  </section>
  <ErrorBox v-else-if="refused" :issue="refused" />
  <section v-else-if="errors.length" class="card" aria-label="Job">
    <div class="row">
      <StatusPill :status="cancelled ? 'cancelled' : 'failed'" />
      <span class="grow">{{ cancelled ? 'It was cancelled, and found nothing.' : 'It did not end well.' }}</span>
      <RouterLink v-if="run" class="button small" :to="pageIn(level, 'runs', run)">Open its run</RouterLink>
    </div>
    <ErrorBox v-for="(issue, at) in cancelled ? [] : errors" :key="at" :issue="issue" />
  </section>
  <WarningList v-else-if="warnings.length" :warnings="warnings" />
</template>
