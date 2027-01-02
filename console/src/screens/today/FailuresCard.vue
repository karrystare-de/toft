<script setup lang="ts">
// What failed in the last three days, and, after more than three away, since the visit before that. One
// goes as its reader has seen it. Those from before the three days stay until then, and go in one press too:
// those that stand here then and no other. Those after which the same call went well show only to who asks
// for them: the line under the page's title counts them, and opens them here (`toMended`).
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { notActive, pageIn, withQuery } from '../../levels'
import { asItIs } from '../../looking'
import { toRow } from '../../rows'
import { many, number } from '../../text'
import { timed } from '../../time'
import { useKept } from '../../visits'
import FailedRow from './FailedRow.vue'
import PartCard from './PartCard.vue'
import RefusedLine from './RefusedLine.vue'
import type { Part } from './parts'
import type { Failed } from './shapes'

const props = defineProps<{
  level: string; part: Part<'failures'>
  /** Those that ran well since show too. */
  withMended: boolean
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
const from = computed(() => {
  const { older: some, mended: well, back_to: visit } = props.part.is ?? {}
  return visit && (some || well) ? `since your visit, ${timed(visit)}` : 'last 3 days'
})
const mended = computed(() => (props.withMended ? props.part.is?.mended_runs ?? [] : []))
/** Whether the words on how many more there are belong to the last row of the card: not once others follow. */
const isRest = (words: boolean) => (words && !mended.value.length ? '' : undefined)
const mendedCut = computed(() => (props.withMended ? (props.part.is?.mended ?? 0) - mended.value.length : 0))
const rowOf = (run: Failed) => ({
  level: props.level, run, making: props.making(run.run_id), busy: props.busy, noLog: props.noLog,
  onAgain: () => emit('again', run.run_id), onNote: (text: string) => emit('note', text), onSeen: () => emit('seen', [run.run_id], run.run_id),
})
const card = useTemplateRef('card')
defineExpose({
  /** Go to the first of those that ran well since, once they show. */
  toMended: () => toRow(card.value?.box, props.part.is?.mended_runs?.[0]?.run_id ?? ''),
})
</script>

<template>
  <PartCard ref="card" :part="part" title="Recent failures" :count="from" rows="failures">
    <FailedRow v-for="run in shown" :key="run.run_id" v-bind="rowOf(run)" />
    <p v-if="hidden" class="muted small">{{ many(hidden, 'failure') }} from before the last 3 days {{ hidden === 1 ? 'is' : 'are' }} further down.</p>
    <div v-if="runs.length > FIRST" :data-rest="isRest(!all)"><KeyButton alike small @press="all = !all">{{ all ? 'Show fewer' : `Show ${runs.length - FIRST} more` }}</KeyButton></div>
    <p v-if="cut > 0" class="small" :data-rest="isRest(runs.length <= FIRST)">And {{ number(cut) }} more among the runs that <RouterLink :to="among('failed')">failed</RouterLink>, <RouterLink :to="among('interrupted')">were interrupted</RouterLink>, or <RouterLink :to="among('partial')">did a part of it</RouterLink>.</p>
    <p v-if="!runs.length && part.whole" class="muted">{{ part.is?.mended ? `Nothing is left to look at: ${number(part.is.mended)} failed and ran well since.` : 'Nothing failed in the last 3 days.' }} <RouterLink :to="asItIs(pageIn(level, 'runs'))">Every run</RouterLink> is in Runs and jobs.</p>
    <RefusedLine :level="level" :calls="part.is?.refused" />
    <div v-if="older.length" class="row tight">
      <span class="muted small grow">{{ many(older.length, 'failure') }} here from before the last 3 days.</span>
      <KeyButton alike small :unavailable="notActive(level) ?? making('older')" @press="emit('seen', older, 'older')">All seen</KeyButton>
    </div>
    <FailedRow v-for="run in mended" :key="run.run_id" v-bind="rowOf(run)" />
    <p v-if="mendedCut > 0" class="small" data-rest>And {{ number(mendedCut) }} more that ran well since, among the <RouterLink :to="among('failed')">failed runs</RouterLink>.</p>
  </PartCard>
</template>
