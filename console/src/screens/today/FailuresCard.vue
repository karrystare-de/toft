<script setup lang="ts">
// What failed in the last three days, and, after more than three away, since the visit before that. One
// that was run again well since says so, and stays. One goes as its reader has seen it. Those from before
// the three days stay until then, and go in one press too: those that stand here then and no other.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { notActive, pageIn, withQuery } from '../../levels'
import { asItIs } from '../../looking'
import { statusLabel } from '../../status'
import { many, number, visible } from '../../text'
import { timed } from '../../time'
import { useKept } from '../../visits'
import PartCard from './PartCard.vue'
import RefusedLine from './RefusedLine.vue'
import type { Part } from './parts'
import type { Failed } from './shapes'

const props = defineProps<{
  level: string; part: Part<'failures'>
  /** Why one of them, or `older` ones in one press, can't be said to be seen now. */
  making: (one: string) => string | null
  /** Why none can be run again now. */
  busy: string | null
  /** Why nothing can be noted in the log. */
  noLog: string | null
}>()
const emit = defineEmits<{ again: [run: string]; note: [text: string]; seen: [runs: string[], one: string] }>()
const FIRST = 6
const all = ref(false)
useKept('the day: all failures', all)
const runs = computed(() => props.part.is?.runs ?? [])
const shown = computed(() => (all.value ? runs.value : runs.value.slice(0, FIRST)))
const cut = computed(() => (props.part.is?.total ?? 0) - runs.value.length)
/** Those from before the last three days that stand here. */
const older = computed(() => shown.value.filter(({ older: is }) => is).map(({ run_id }) => run_id))
/** Those that are behind "Show more", where nobody sees them. */
const hidden = computed(() => runs.value.filter(({ older: is }) => is).length - older.value.length)
const among = (status: string) => withQuery(pageIn(props.level, 'runs'), { status })
const from = computed(() => (props.part.is?.older && props.part.is.back_to ? `since your visit, ${timed(props.part.is.back_to)}` : 'last 3 days'))
const called = ({ operation, about }: Failed) => visible(about ? `${operation} ${about}` : operation)
const noted = (run: Failed) => `${run.operation}${run.about ? ` ${run.about}` : ''} ${statusLabel(run.status)}: `
</script>

<template>
  <PartCard :part="part" title="Recent failures" :count="from" rows="failures">
    <div v-for="run in shown" :key="run.run_id" class="day-row is-run" :class="{ 'is-well': run.ran_well }" :data-row="run.run_id">
      <div class="row tight">
        <StatusDot :status="run.status" />
        <RouterLink class="grow plain strong" :to="pageIn(level, 'runs', run.run_id)">{{ called(run) }}</RouterLink>
        <TimeOf class="muted small" :at="run.ended_at ?? run.started_at" />
      </div>
      <p v-if="run.ran_well" class="small">Ran well since, <RouterLink :to="pageIn(level, 'runs', run.ran_well.run_id)"><TimeOf :at="run.ran_well.at" /></RouterLink>.</p>
      <p v-if="run.error" class="day-why small"><SaidWords :text="run.error" /></p>
      <div class="row tight">
        <KeyButton in-row="run" small :unavailable="busy" @press="emit('again', run.run_id)">Re-run<span class="hidden">: {{ called(run) }}</span></KeyButton>
        <KeyButton alike small :unavailable="noLog" @press="emit('note', noted(run))">Note in log<span class="hidden">: {{ called(run) }}</span></KeyButton>
        <KeyButton alike small :unavailable="notActive(level) ?? making(run.run_id)" @press="emit('seen', [run.run_id], run.run_id)">Seen<span class="hidden">: {{ called(run) }}</span></KeyButton>
      </div>
    </div>
    <p v-if="hidden" class="muted small">{{ many(hidden, 'failure') }} from before the last 3 days {{ hidden === 1 ? 'is' : 'are' }} further down.</p>
    <div v-if="runs.length > FIRST" :data-rest="all ? undefined : ''"><KeyButton alike small @press="all = !all">{{ all ? 'Show fewer' : `Show ${runs.length - FIRST} more` }}</KeyButton></div>
    <p v-if="cut > 0" class="small" :data-rest="runs.length > FIRST ? undefined : ''">And {{ number(cut) }} more among the runs that <RouterLink :to="among('failed')">failed</RouterLink>, <RouterLink :to="among('interrupted')">were interrupted</RouterLink>, or <RouterLink :to="among('partial')">did a part of it</RouterLink>.</p>
    <p v-if="!runs.length && part.whole" class="muted">Nothing failed in the last 3 days. <RouterLink :to="asItIs(pageIn(level, 'runs'))">Every run</RouterLink> is in Runs and jobs.</p>
    <RefusedLine :level="level" :calls="part.is?.refused" />
    <div v-if="older.length" class="row tight">
      <span class="muted small grow">{{ many(older.length, 'failure') }} here from before the last 3 days.</span>
      <KeyButton alike small :unavailable="notActive(level) ?? making('older')" @press="emit('seen', older, 'older')">All seen</KeyButton>
    </div>
  </PartCard>
</template>
