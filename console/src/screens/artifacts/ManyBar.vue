<script setup lang="ts">
// One change to all that is ticked in a list: tags put on or taken off, another kind, the archive. It stays at
// the foot of the window while the list goes on under it, and stands after the list: so no row moves away from
// under its reader as the first one is ticked. It stands as long as anything is ticked, in sight or not.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { inLevel, post } from '../../api'
import { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { useFoot } from '../../foot'
import { useOverPage, useOwnKeys } from '../../keys'
import { attempt } from '../../notices'
import { rowOf, toRow } from '../../rows'
import UsedFirst from '../pipelines/UsedFirst.vue'
import { useUnlessUsed } from '../pipelines/uses'
import { many as counted } from '../tasks/tasks'
import KindSelect from './KindSelect.vue'
import { type Answer, bodyOf, calledIn, linesOf, type Noun, saidOf, saidOfOne, type What } from './many'
import { tagsIn } from './tagged'
import TagField from './TagField.vue'
import { MOST_AT_ONCE, type Row, type Ticks } from './ticks'

const props = defineProps<{ level: string; ticks: Ticks; noun: Noun; then: () => Promise<unknown> }>()
const { chosen, hidden } = props.ticks
/** Whether the bar stands: what is ticked and doesn't show is said too. */
const stands = computed(() => chosen.value.length + hidden.value > 0)
const noneShows = computed(() => (chosen.value.length ? null : 'None that is ticked shows here'))
const what = ref<Exclude<What, 'archive'>>('tag')
const [tags, kind] = [ref(''), ref('')]
const to = computed(() => (what.value === 'kind' ? kind.value : tags.value))

/** What it would do, and of what that was asked: it says nothing of others ticked since. */
const said = shallowRef<{ of: string; answer: Answer } | null>(null)
const question = computed(() => JSON.stringify([what.value, bodyOf(what.value, chosen.value, to.value)]))
const would = computed(() => (said.value?.of === question.value ? said.value.answer : null))
async function ask(): Promise<void> {
  const [of, body] = [question.value, bodyOf(what.value, chosen.value, to.value)]
  await attempt(async () => { said.value = { of, answer: await post<Answer>(inLevel(props.level, 'many', what.value), { ...body, dry_run: true }) } })
}

const [field, kinds] = [useTemplateRef('field'), useTemplateRef('kinds')]
async function turnTo(other: typeof what.value): Promise<void> {
  what.value = other
  await nextTick()
  ;(field.value ?? kinds.value)?.focus()
}
/** The tags of those that are ticked: only these can be taken off. */
const theirs = computed(() => [...new Set(chosen.value.flatMap((row) => row.tags))].sort((a, b) => a.localeCompare(b)))
const noKind = computed(() => (chosen.value.every(({ type }) => type === 'document') ? null : 'Only documents have a kind that can be changed'))
watch(noKind, (why) => { if (why && what.value === 'kind') what.value = 'tag' })

const { change, making } = useChanges(() => props.level, () => props.then())
const { asking, looking, unlessUsed } = useUnlessUsed(() => props.level)
const tooMany = computed(() => (chosen.value.length > MOST_AT_ONCE ? `At most ${MOST_AT_ONCE} at once` : null))
const busy = computed(() => noneShows.value ?? tooMany.value ?? looking.value ?? making.value)
const missing = computed(() => {
  if (what.value === 'kind') return kind.value ? null : 'Pick a kind first'
  return tagsIn(tags.value).length ? null : 'Type a tag first'
})

const bar = useTemplateRef('bar')
useFoot(() => bar.value)
/** One that is ticked with the mouse at the foot of the window would lie under the bar. */
watch(props.ticks.tickedNow, async (one) => {
  await nextTick()
  const rows = bar.value?.closest('.page')?.querySelectorAll<HTMLElement>('[data-row]') ?? []
  ;[...rows].find(({ dataset }) => dataset.row === one?.id)?.scrollIntoView?.({ block: 'nearest' })
})
/** Ctrl+Enter opens a row in a tab, and does this only while its reader is in the bar. */
const isIn = ref(false)
let cameFrom: string | undefined // the row that its reader was at
function came({ relatedTarget }: FocusEvent): void {
  isIn.value = true
  const row = relatedTarget instanceof HTMLElement && !bar.value?.contains(relatedTarget) ? rowOf(relatedTarget) : null
  if (row) cameFrom = row.dataset.row
}
/** The bar goes with the last tick: who was in it is at their row again, or at the first one. */
async function goingOn(page: Element | null | undefined): Promise<void> {
  await nextTick()
  const isLost = () => !document.activeElement || document.activeElement === document.body
  if (isLost()) await toRow(page, cameFrom)
  if (isLost()) await toRow(page)
}
async function none(): Promise<void> {
  const page = bar.value?.contains(document.activeElement) ? bar.value.closest('.page') : null
  props.ticks.none()
  if (page) await goingOn(page)
}
/** Do it to those that show. Those that were left as they are stay ticked, and the notice says which. */
async function give(does: What, value: string, those: readonly Row[] = chosen.value): Promise<void> {
  const page = bar.value?.contains(document.activeElement) ? bar.value.closest('.page') : null
  let left: string[] = []
  const done = await change<Answer>(['many', does], bodyOf(does, those, value), (answer) => {
    left = linesOf(answer).filter(({ why }) => why).map(({ id }) => id)
    return saidOf(does, answer, props.noun, value)
  })
  if (!done) return
  props.ticks.done(those, new Set(left))
  if (does !== 'kind' && does !== 'archive' && !left.length) tags.value = '' // else once more, to those as they are now
  if (page) await goingOn(page)
}
const go = () => { if (!busy.value && !missing.value) void give(what.value, to.value) }
/** It may ask first, or look for a while: what it is about is what was ticked at the press. */
function archive(): void {
  const those = chosen.value
  void unlessUsed(those, those.length === 1 ? 'Archive it' : 'Archive them', async () => {
    await give('archive', '', those)
    isAfter.value = true
  })
}

useOwnKeys()
/** Del was for the rows, and a second one is no press on the view that found them: until its reader goes
 * somewhere else, by a key or the mouse. */
const isAfter = ref(false)
useOverPage(() => (stands.value || isAfter.value ? 'remove' : null)) // of the view that is open
const ELSEWHERE = ['focusin', 'pointerdown'] as const
const elsewhere = () => { isAfter.value = false }
onMounted(() => { for (const how of ELSEWHERE) document.addEventListener(how, elsewhere) })
onBeforeUnmount(() => { for (const how of ELSEWHERE) document.removeEventListener(how, elsewhere) })
</script>

<template>
  <section v-if="stands" ref="bar" class="many-bar" data-foot aria-label="Change several" @focusin="came" @focusout="isIn = false">
    <div class="row">
      <b v-if="chosen.length" role="status">{{ counted(chosen.length, noun) }} selected</b>
      <b v-else role="status">{{ counted(hidden, noun) }} {{ hidden === 1 ? 'is ticked, and does not show here' : 'are ticked, and none of them shows here' }}</b>
      <span v-if="tooMany" class="small">{{ tooMany }}: untick {{ chosen.length - MOST_AT_ONCE }} first.</span>
      <span v-if="hidden && chosen.length" class="muted small">{{ hidden }} more {{ hidden === 1 ? 'stays ticked, but does not show: it is' : 'stay ticked, but do not show: they are' }} not changed.</span>
      <span v-else-if="hidden" class="muted small">Only what shows is changed. Another order, or more rows, may have {{ hidden === 1 ? 'it' : 'them' }}.</span>
      <div class="segments" role="group" aria-label="What to change">
        <KeyButton act="tag" small look="segment" :current="what === 'tag'" @press="turnTo('tag')">Add tags</KeyButton>
        <KeyButton alike small look="segment" :current="what === 'untag'" @press="turnTo('untag')">Remove tags</KeyButton>
        <KeyButton alike small look="segment" :current="what === 'kind'" :unavailable="noKind" @press="turnTo('kind')">Kind</KeyButton>
      </div>
      <KeyButton act="pickNone" small @press="none">Select none</KeyButton>
    </div>
    <div class="row">
      <KindSelect v-if="what === 'kind'" ref="kinds" v-model="kind" :level="level" />
      <TagField
        v-else ref="field" :key="what" v-model="tags" several up :level="level" :among="what === 'untag' ? theirs : null" :maxlength="400"
        :label="what === 'tag' ? 'Tags to add, with commas between' : 'Tags to remove, with commas between'" placeholder="oracle/performance, reload" @enter="go"
      />
      <KeyButton alike small :unavailable="noneShows ?? missing ?? tooMany" @press="ask">See what would change</KeyButton>
      <KeyButton v-bind="isIn ? { act: 'doIt' as const } : { alike: true as const }" look="main" small :unavailable="noneShows ?? missing ?? busy" @press="go">{{ what === 'tag' ? 'Tag' : what === 'untag' ? 'Untag' : 'Change' }} {{ counted(would?.changed ?? chosen.length, noun) }}</KeyButton>
      <KeyButton act="remove" small :unavailable="busy" @press="archive">Archive {{ counted(chosen.length, noun) }}</KeyButton>
    </div>
    <div v-if="would" class="stack" role="status">
      <div>
        <span class="pill is-dry_run">dry run</span>{{ ' ' }}
        <b>{{ counted(would.changed, noun) }} would change{{ would.unchanged + would.left ? `, ${would.unchanged + would.left} would not` : '' }}.</b> Nothing is changed yet.
      </div>
      <ul class="would">
        <li v-for="one in linesOf(would)" :key="one.id"><span>{{ calledIn(one) }}</span><span :class="{ muted: !one.changes }">{{ saidOfOne(what, one) }}</span></li>
      </ul>
    </div>
  </section>
  <UsedFirst v-model="asking" />
</template>
