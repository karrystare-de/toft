<script setup lang="ts">
// What stands over a design's text: the stages it goes through, and the version agreed on with how
// far the text and the checklist are from there. A later stage asks first while something is open
// still, and so does building while nothing is built; no move is ever refused for it.
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { monthDay } from '../../days'
import { followLost } from '../../focus'
import { inWords, visible } from '../../text'
import { midnight, wholeMoment } from '../../time'
import CompareBox from '../documents/CompareBox.vue'
import type { Link } from '../artifacts/shapes'
import type { Document } from '../documents/shapes'
import ChecklistBar from './ChecklistBar.vue'
import type { DesignActs } from './design'
import { BUILDING, CHECKED, isAhead, many, STAGES, STILL_OPEN } from './shapes'

const props = defineProps<{
  level: string; document: Document; acts: DesignActs
  /** Why nothing of it can be changed here; and why not now. */
  fixed: string | null
  making: string | null
  /** The projects that implement it; null while that isn't known. */
  projects: Link[] | null
  /** Move it to a stage, after the move that is on its way; `known`: what was said of it before. */
  moveTo: (stage: string, known?: readonly string[]) => Promise<unknown>
  /** Something else on the page has the key that compares. */
  keyless: boolean
}>()
const emit = defineEmits<{ checklist: [] }>()
const design = computed(() => props.acts.design.value)
/** The one that was pressed last, until it is there or was refused: it shows as it will be. */
const going = ref<string | null>(null)
const stage = computed(() => going.value ?? props.document.fields.stage ?? '')
const passed = (one: string) => STAGES.findIndex((each) => each === one) < STAGES.findIndex((each) => each === stage.value)

const asking = ref<string | null>(null)
watch(props.acts.starting, (on) => { if (on) asking.value = null }) // from the page's own button
const questions = computed(() => design.value?.questions.map(({ text }) => text) ?? [])
const lines = computed(() => design.value?.checklist.filter((line) => !props.acts.isTicked(line)).map(({ text }) => text) ?? [])
const isOpen = computed(() => questions.value.length + lines.value.length > 0)
/** Nothing is built of it, as far as is known here. */
const isUnbuilt = (to: string | null) => to === BUILDING && props.projects?.length === 0
function move(to: string): void {
  if (to === stage.value) asking.value = null
  else if (isAhead(STAGES, stage.value, to) && (isOpen.value || isUnbuilt(to))) asking.value = to
  else void go(to)
}
let moves = 0
/** `known`: what is open was said, and its warnings say nothing new. */
async function go(to: string, known: readonly string[] = []): Promise<void> {
  asking.value = null
  going.value = to
  const mine = ++moves
  await props.moveTo(to, known)
  if (mine === moves) going.value = null
}
const asks = computed(() => {
  const open = [[questions.value.length, 'open question'], [lines.value.length, 'checklist line']] as const
  const said = open.flatMap(([n, what]) => (n ? [many(n, what)] : []))
  if (!said.length) return 'No project implements this design yet.'
  return `${said.join(' and ')} ${questions.value.length + lines.value.length === 1 ? 'is' : 'are'} still open.`
})
const NAMED = 3 // of what is open, how many are named
const named = (texts: string[]) => texts.slice(0, NAMED).map((text) => `“${visible(text)}”`).join(', ') + (texts.length > NAMED ? `, and ${texts.length - NAMED} more` : '')
/** Leave the stage as it is, for something else to do first; the focus is back where it was by then. */
async function instead(what: () => void): Promise<void> {
  asking.value = null
  await nextTick()
  what()
}
const comparing = ref(false)
const isTyped = computed(() => props.acts.unversioned.value)
const since = computed(() => {
  const versions = props.acts.since.value ? `${many(props.acts.since.value, 'version')} since` : null
  return isTyped.value ? versions ? `${versions}, and more in no version yet` : 'changed since, in no version yet' : versions ?? 'the last version'
})
const nothing = computed(() => (isTyped.value ? 'What changed since is in no version yet: Save version makes one' : 'It is the last version: nothing changed since'))
// each of the two goes with what it does or what takes that back, and the other stands in its place
const [compare, mark] = [useTemplateRef('compare'), useTemplateRef('mark')]
followLost(() => design.value?.baseline, () => compare.value ?? mark.value)
</script>

<template>
  <div class="row design-stages" role="group" aria-label="Stage">
    <KeyButton v-for="one in STAGES" :key="one" alike look="chip" :current="one === stage" :unavailable="fixed ?? making" @press="move(one)"><span v-if="passed(one)" aria-hidden="true">✓</span>{{ inWords(one) }}</KeyButton>
  </div>
  <ConfirmBox v-if="asking" :key="asking" :title="asks" keep="Cancel" does="Move anyway" @keep="asking = null" @act="go(asking, STILL_OPEN)">
    <span v-if="isUnbuilt(asking)">Building usually has a project that implements this design. None does yet.</span>
    <span v-else-if="CHECKED.includes(asking) && lines.length">“{{ inWords(asking) }}” usually means that the checklist is done.</span>
    <ul v-if="isOpen" class="still-open">
      <li v-if="questions.length">Open questions: {{ named(questions) }}</li>
      <li v-if="lines.length">Checklist: {{ named(lines) }}</li>
    </ul>
    <KeyButton v-if="lines.length" act="checklist" small @press="instead(() => emit('checklist'))">Show the checklist</KeyButton>
    <KeyButton v-if="isUnbuilt(asking)" act="project" small @press="instead(() => acts.startHere())">Start a project</KeyButton>
  </ConfirmBox>
  <div v-if="design" class="row design-base">
    <template v-if="design.baseline">
      <span class="pill stage-designed">baseline v{{ design.baseline }}</span>
      <span class="muted" :title="wholeMoment(design.baseline_saved_at)">{{ design.baseline_name ? `${visible(design.baseline_name)}, ` : '' }}{{ monthDay(wholeMoment(design.baseline_saved_at).slice(0, 10), midnight()) }} · {{ since }}</span>
      <KeyButton ref="compare" v-bind="keyless ? { alike: true as const } : { act: 'compare' as const }" small :unavailable="acts.since.value ? null : nothing" @press="comparing = true">See what changed</KeyButton>
    </template>
    <template v-else>
      <span class="muted">No baseline yet: it is the version everyone agreed on.</span>
      <KeyButton v-if="!fixed" ref="mark" v-bind="keyless ? { alike: true as const } : { act: 'markVersion' as const }" small :unavailable="acts.making.value" @press="acts.markNow()">Mark version {{ acts.latest.value + (isTyped ? 1 : 0) }}</KeyButton>
    </template>
    <span class="grow" />
    <span class="muted">Checklist</span><ChecklistBar :ticked="design.ticked" :lines="design.lines" />
  </div>
  <CompareBox
    v-if="comparing && design?.baseline" :id="document.id" :level="level" :a="design.baseline" :b="acts.latest.value"
    :title="`The baseline, version ${design.baseline} → version ${acts.latest.value}`" @close="comparing = false"
  />
</template>
