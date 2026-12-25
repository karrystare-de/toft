<script setup lang="ts">
// What was started about a thing, the newest first: how each goes, with the log of one of them, a
// button that ends it, and what went wrong. Its keys come before the page's.
import { computed, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import WarningList from '../../components/WarningList.vue'
import { followLost } from '../../focus'
import { useOwnKeys } from '../../keys'
import { pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { statusLabel } from '../../status'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import RunLog from '../runs/RunLog.vue'
import type { Call, Calls } from './calls'

const props = defineProps<{
  calls: Calls
  /** What one that ended well did, in a sentence, where its log does not say it. */
  told?: (call: Call) => string
}>()
useOwnKeys()
const { calls, lost, put } = props.calls
const { level } = props.calls

/** Whose log shows: the last one that was started, or the one that was picked; '' for none. */
const picked = ref<string | null>(null)
const newest = computed(() => calls.value[0]?.key)
watch(newest, (now, was) => { if (now !== was) picked.value = null })
const open = computed(() => (picked.value === '' ? undefined : calls.value.find(({ key }) => key === (picked.value ?? newest.value))))
const toggle = ({ key }: Call) => { picked.value = open.value?.key === key ? '' : key }

/** Whether a cancel ends it: a call that waits for nothing but toft itself is waited for. */
const stops = (call: Call) => call.stops && !!call.run_id && !call.ended
/** The one Alt+C asks about: the one whose log shows, or the last that can be ended. */
const ends = computed(() => (open.value && stops(open.value) ? open.value : calls.value.find(stops)))

const asked = shallowRef<Call | null>(null)
const asking = computed(() => calls.value.find(({ key, ended }) => key === asked.value?.key && !ended))
async function cancel(call: Call): Promise<void> {
  asked.value = null
  if (await attempt(() => post(inLevel(level, 'runs', call.run_id ?? '', 'cancel')))) changed(`Cancelled ${call.operation}.`)
}
/** For a screen reader: how the last one ended. */
const said = ref('')
watch(calls, (now, was) => {
  const over = now.find(({ key, ended }) => ended && was.some((one) => one.key === key && !one.ended))
  if (over?.ended) said.value = `${over.says} ${statusLabel(over.ended.status)}.`
})
const box = ref<HTMLElement | null>(null)
followLost(calls, () => box.value)
const words = (call: Call) => (call.ended && !call.ended.errors.length ? props.told?.(call) ?? '' : '')
</script>

<template>
  <section v-if="calls.length" ref="box" class="card started-calls" tabindex="-1" aria-label="Started from here">
    <span class="hidden" role="status">{{ said }}</span>
    <ErrorBox v-if="lost" :issue="lost" />
    <div v-for="call in calls" :key="call.key" class="started-call" :class="{ 'is-open': open === call }">
      <div class="row">
        <StatusPill :status="call.ended?.status ?? 'running'" />
        <b>{{ visible(call.says) }}</b>
        <span v-if="call.says !== call.operation" class="muted mono small">{{ visible(call.operation) }}</span>
        <span class="muted small grow" :title="wholeMoment(call.at)">{{ startedAt(call.at) }}</span>
        <KeyButton v-if="call.run_id" alike small :on="open === call" @press="toggle(call)">Log<span class="hidden"> of {{ visible(call.says) }}</span></KeyButton>
        <template v-if="stops(call)">
          <KeyButton v-if="ends === call" keys="Alt+C" small look="danger" @press="asked = call">Cancel…</KeyButton>
          <KeyButton v-else alike small look="danger" @press="asked = call">Cancel…<span class="hidden"> {{ visible(call.says) }}</span></KeyButton>
        </template>
        <RouterLink v-if="call.run_id" :to="pageIn(level, 'runs', call.run_id)">Open its run<span class="hidden"> ({{ visible(call.says) }})</span></RouterLink>
        <KeyButton v-if="call.ended" alike look="bare" :label="`Put away ${visible(call.says)}`" @press="put(call.key)">×</KeyButton>
      </div>
      <ConfirmBox v-if="asking === call" danger :title="`Cancel ${visible(call.says)}?`" keep="Keep running" act="Cancel run" @keep="asked = null" @act="cancel(call)">
        <span>The program it waits for is told to stop, then ended, and the run is recorded as cancelled. What it wrote before stays.</span>
      </ConfirmBox>
      <template v-if="call.ended">
        <ErrorBox v-for="(issue, at) in call.ended.errors" :key="at" :issue="issue" />
        <WarningList :warnings="call.ended.warnings" />
        <p v-if="words(call)" class="small">{{ visible(words(call)) }}</p>
      </template>
      <RunLog v-if="open === call && call.run_id" :level="level" :run-id="call.run_id" :running="!call.ended" brief />
    </div>
  </section>
</template>
