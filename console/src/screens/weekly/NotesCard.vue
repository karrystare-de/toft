<script setup lang="ts">
// The review's own words, and its finish. What is typed is a draft of the finish (`drafts.ts`), kept from
// the first letter, and goes with it into the review's document. The server says whether anything is left
// to decide, whatever this page shows by then.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import DraftLine from '../../components/DraftLine.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useDraft } from '../../drafts'
import { attempt, awayFrom, changed, namesNothing, tell, tellFailure, tellNotDone } from '../../notices'
import { isNotRun } from '../../sending'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import type { FinishDone } from './shapes'
import { notesOf, numberOf } from './week'

const props = defineProps<{
  level: string
  /** The week that shows, by its name: at midnight `this` is another one. */
  week: string
  /** Why nothing can be changed here. */
  fixed: string | null
  /** Why it can't be finished yet, as far as this page knows. */
  waits: string | null
  /** Shows what there is now, and says whether the week is finished. */
  look: () => Promise<boolean>
}>()
const LONGEST = 20_000 // characters
const draft = useDraft(() => notesOf(props.level, props.week))
const notes = computed(() => (draft.text?.texts.notes ?? '') as string)
const box = useTemplateRef('box')
function type(now: string): void {
  refused.value = null
  draft.keeper?.typed({ texts: { notes: now }, was: {} }, !now)
}

const card = useTemplateRef('card')
defineExpose({ box: () => card.value })
let left = false
onBeforeUnmount(() => { left = true })
const { alone, making } = useOneAtATime()
const refused = shallowRef<Failure | null>(null)
const finishing = ref(false)
watch(() => props.waits, (now) => { if (!now) refused.value = null }) // all that it named is decided
const unavailable = computed(() => props.fixed ?? making.value ?? props.waits
  ?? (draft.keeper?.state.phase === 'apart' ? 'Two texts were typed as its notes: say first which one goes on' : null))
/** Without notes on this page, the console takes what another window typed by now. */
const finish = () => alone(async () => {
  const { level, week, look } = props
  const saves = draft.saves()
  let done = null as (FinishDone & Told) | null
  let why = null as Failure | null
  refused.value = null
  finishing.value = true
  await attempt(async () => {
    done = await post<FinishDone & Told>(inLevel(level, 'review', week, 'finish'), saves ? { notes: saves.text.texts.notes, draft: saves.draft } : {})
    void saves?.over(true) // before the page shows the finished week, where a draft is one that is left
    return done
  }, (failure) => { why = failure })
  if (done) changed(`Finished week ${numberOf(week)}: its review is “${visible(done.title)}” (day.week_finish).`, takenBack(level, done, look))
  const failure = why as Failure | null
  refused.value = failure
  // a browser sends a request again whose answer was lost, and the second one finds the week finished: the
  // console knows whether this very text is saved
  const isTwice = failure?.code === 'WEEK_FINISHED'
  const isSaved = failure && saves?.over(isTwice || isNotRun(failure) ? null : false)
  const isFinished = await look()
  finishing.value = false
  if (!failure) return
  if (isFinished && (saves ? await isSaved : isNotRun(failure))) tell(`Week ${numberOf(week)} is finished, though the answer that said so was lost.`, { on: awayFrom(level, namesNothing(`week ${numberOf(week)} is finished.`)) })
  else if (left && isTwice) tellFailure(failure)
  else if (left) tellNotDone(level, failure, `Week ${numberOf(week)}`, 'finished', { not: `Week ${numberOf(week)} was not finished by that` })
})
</script>

<template>
  <section ref="card" class="card week-card" tabindex="-1" aria-label="Notes for next week">
    <h2>Notes for next week</h2>
    <DraftLine :draft="draft" open :fixed="fixed" @gone="box?.focus()" />
    <textarea
      ref="box" :value="notes" aria-label="Notes for next week" placeholder="What to keep, what to change" rows="5" :maxlength="LONGEST" :disabled="!!fixed"
      autocomplete="one-time-code" form="nowhere" @input="type(($event.target as HTMLTextAreaElement).value)"
    />
    <div class="row end">
      <span class="muted small grow"><KeptLine v-if="draft.keeper && draft.text" :state="draft.keeper.state" /><template v-else>They stand first in the review’s document.</template></span>
      <KeyButton v-if="draft.text" alike small :unavailable="fixed" @press="draft.discard(() => box?.focus())">Discard</KeyButton>
      <KeyButton act="finish" look="main" :unavailable="unavailable" @press="finish">{{ finishing ? 'Finishing…' : 'Finish the review' }}</KeyButton>
    </div>
    <p v-if="waits && !fixed" class="muted small">{{ waits }}.</p>
    <ErrorBox v-if="refused" :issue="refused" />
  </section>
</template>
