<script setup lang="ts">
// What stands over a design's text: the stages it goes through, and the version agreed on with how
// far the text and the checklist are from there. A stage that usually means the checklist is done
// asks first when it isn't.
import { computed, ref, useTemplateRef } from 'vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { monthDay } from '../../days'
import { followLost } from '../../focus'
import { inWords, visible } from '../../text'
import { midnight, wholeMoment } from '../../time'
import CompareBox from '../documents/CompareBox.vue'
import type { Document } from '../documents/shapes'
import ChecklistBar from './ChecklistBar.vue'
import type { DesignActs } from './design'
import { CHECKED, many, STAGES } from './shapes'

const props = defineProps<{
  level: string; document: Document; acts: DesignActs
  /** Why nothing of it can be changed here; and why not now. */
  fixed: string | null
  making: string | null
  /** Move it to a stage, after the move that is on its way. */
  moveTo: (stage: string) => Promise<unknown>
}>()
const emit = defineEmits<{ checklist: [] }>()
const design = computed(() => props.acts.design.value)
/** The one that was pressed last, until it is there or was refused: it shows as it will be. */
const going = ref<string | null>(null)
const stage = computed(() => going.value ?? props.document.fields.stage ?? '')
const passed = (one: string) => STAGES.findIndex((each) => each === one) < STAGES.findIndex((each) => each === stage.value)

const asking = ref<string | null>(null)
const open = computed(() => (design.value ? design.value.lines - design.value.ticked : 0))
function move(to: string): void {
  if (to === stage.value) asking.value = null
  else if (CHECKED.includes(to) && !CHECKED.includes(stage.value) && open.value) asking.value = to
  else void go(to)
}
let moves = 0
async function go(to: string): Promise<void> {
  asking.value = null
  going.value = to
  const mine = ++moves
  await props.moveTo(to)
  if (mine === moves) going.value = null
}
function look(): void {
  asking.value = null
  emit('checklist')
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
/** In the trash that key is Restore's. */
const whatKeys = computed(() => (props.document.status === 'trashed' ? { alike: true as const } : { keys: 'Alt+W' }))
</script>

<template>
  <div class="row design-stages" role="group" aria-label="Stage">
    <KeyButton v-for="one in STAGES" :key="one" alike look="chip" :current="one === stage" :unavailable="fixed ?? making" @press="move(one)"><span v-if="passed(one)" aria-hidden="true">✓</span>{{ inWords(one) }}</KeyButton>
  </div>
  <ConfirmBox v-if="asking" :key="asking" :title="`${many(open, 'checklist line')} ${open === 1 ? 'is' : 'are'} still open.`" keep="Cancel" act="Move anyway" @keep="asking = null" @act="go(asking)">
    <span>“{{ inWords(asking) }}” usually means that the checklist is done.</span>
    <KeyButton keys="Alt+F" small @press="look">Show the checklist</KeyButton>
  </ConfirmBox>
  <div v-if="design" class="row design-base">
    <template v-if="design.baseline">
      <span class="pill stage-designed">baseline v{{ design.baseline }}</span>
      <span class="muted" :title="wholeMoment(design.baseline_saved_at)">{{ design.baseline_name ? `${visible(design.baseline_name)}, ` : '' }}{{ monthDay(wholeMoment(design.baseline_saved_at).slice(0, 10), midnight()) }} · {{ since }}</span>
      <KeyButton ref="compare" v-bind="whatKeys" small :unavailable="acts.since.value ? null : nothing" @press="comparing = true">See what changed</KeyButton>
    </template>
    <template v-else>
      <span class="muted">No baseline yet: it is the version everyone agreed on.</span>
      <KeyButton v-if="!fixed" ref="mark" keys="Alt+W" small :unavailable="acts.making.value" @press="acts.markNow()">Mark version {{ acts.latest.value + (isTyped ? 1 : 0) }}</KeyButton>
    </template>
    <span class="grow" />
    <span class="muted">Checklist</span><ChecklistBar :ticked="design.ticked" :lines="design.lines" />
  </div>
  <CompareBox
    v-if="comparing && design?.baseline" :id="document.id" :level="level" :a="design.baseline" :b="acts.latest.value"
    :title="`The baseline, version ${design.baseline} → version ${acts.latest.value}`" @close="comparing = false"
  />
</template>
