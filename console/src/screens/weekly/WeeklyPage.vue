<script setup lang="ts">
// Screen 5, the weekly review: what got done in a week, what is still open and is planned or dropped
// here, what was written and what failed; then its notes, and its finish. Looking at it makes nothing
// and is no run. Each part is asked for by itself (`week.ts`). It has no list of what a tenant does not
// own: Personal's are reviewed there.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { type Failure, inLevel } from '../../api'
import { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TimedWords from '../../components/TimedWords.vue'
import { plus, shortDay, weekOf } from '../../days'
import { followLost } from '../../focus'
import { notActive, pageIn } from '../../levels'
import { toRow } from '../../rows'
import { many, number } from '../../text'
import { timed } from '../../time'
import { useTitle } from '../../title'
import type { Capture, Sorted } from '../inbox/shapes'
import { deleted, filed } from '../inbox/sorting'
import { type DueSet, saidOfMany, type Seen, type StatusSet } from '../tasks/tasks'
import UpdateBox from '../today/UpdateBox.vue'
import DoneCard from './DoneCard.vue'
import FailedCard from './FailedCard.vue'
import FinishedCard from './FinishedCard.vue'
import NotesCard from './NotesCard.vue'
import OpenCard from './OpenCard.vue'
import PlannedCard from './PlannedCard.vue'
import type { Name, OpenTask } from './shapes'
import { numberOf, type Part, useWeek } from './week'
import WrittenCard from './WrittenCard.vue'

const props = defineProps<{ level: string; week?: string }>()
const { level } = props // the page is made anew for each, and for each week
const router = useRouter()
const { week: of, finished, today, parts, ask } = useWeek(level, props.week ?? 'this')
const stopped = computed(() => notActive(level))

// -- which week -----------------------------------------------------------------------------------
const nth = computed(() => (of.value ? weekOf(of.value.first).week : null))
useTitle(() => (nth.value ? `Weekly review, week ${nth.value}` : null))
/** No part of it could be read, so each says why. */
const isRefused = computed(() => Object.values(parts).every(({ failure }) => failure))
const days = computed(() => (of.value ? `${shortDay(of.value.first, today.value)} to ${shortDay(of.value.last, today.value)}${of.value.over ? '' : ', so far'}` : isRefused.value ? 'not known' : 'asking…'))
const NOT_KNOWN = 'It is not known yet which week this is'
const beside = (days: number) => (of.value ? weekOf(plus(of.value.first, days)).name : null)
const before = computed(() => beside(-7))
const after = computed(() => beside(7))
const isNow = computed(() => !!of.value && !of.value.over)
function toWeek(name: string): void {
  const isThis = !!today.value && weekOf(today.value).name === name
  void router.push(isThis ? pageIn(level, 'review') : pageIn(level, 'review', name))
}
/** The week before this one, while nobody finished it. */
const unfinished = computed(() => (isNow.value && of.value?.before?.finished === false ? of.value.before.week : null))

// -- the four numbers, each the way to its list -----------------------------------------------------
const cards = { done: useTemplateRef('done'), open: useTemplateRef('open'), finished: useTemplateRef('finished'), written: useTemplateRef('written'), failed: useTemplateRef('failed') }
const notes = useTemplateRef('notes')
/** What a part says now: one that can't be asked again is not known, whatever it said before, and nor is
 * one that has not answered on this visit. */
const known = <N extends Name>(name: N) => (parts[name].failure || parts[name].old ? null : (parts[name] as Part<N>).is)
/** Whether there may be more than a part counts, so its 0 says nothing. */
const lacks = (name: Name) => !!known(name) && (!parts[name].whole || (name === 'failed' && !!known('failed')?.deleted))
const counted = (name: Name, many: number | undefined) => (lacks(name) && !many ? null : many ?? null)
const noNumber = (name: Name) => (parts[name].failure ? 'not known' : lacks(name) ? 'not all known' : 'asking…')
const called = (what: string, many: number | undefined) => (many === 1 ? what : `${what}s`)
const tiles = computed((): { name: Name | 'finished'; title: string; many: number | string | null; under: string }[] => {
  const [done, left, written, failed] = [known('done'), known('open'), known('written'), known('failed')]
  return [
    { name: 'done', title: 'Done', many: counted('done', done?.total), under: done?.dropped ? `and ${number(done.dropped)} dropped` : called('task', done?.total) },
    finished.value ? { name: 'finished', title: 'Review', many: 'Finished', under: timed(finished.value.at) }
      : { name: 'open', title: 'Still open', many: counted('open', left?.to_decide), under: left?.to_decide ? 'to plan or drop' : 'all decided' },
    { name: 'written', title: 'Written', many: counted('written', written?.total), under: written?.logs.length ? `and ${many(written.logs.length, 'daily log')}` : called('document', written?.total) },
    { name: 'failed', title: 'Failed', many: counted('failed', failed?.total), under: failed?.total ? (failed.still ? `${number(failed.still)} not run well since` : lacks('failed') ? called('run', failed.total) : 'all ran well since') : 'runs' },
  ]
})
const go = (name: keyof typeof cards) => {
  const box = cards[name].value?.box() ?? null
  if (box?.querySelector('[data-row]')) void toRow(box)
  else box?.focus() // no list, or an empty one
}

// -- what is decided: each is one change, with one Undo ---------------------------------------------
const { change, changeOf, making, makingOf } = useChanges(() => level, () => ask('open', 'done'))
/** One by itself is a row of its own: another row may be pressed meanwhile. */
const those = <Answer extends object>([one, ...others]: string[], ...asked: Parameters<typeof change<Answer>>) =>
  (one && !others.length ? changeOf<Answer>(one, ...asked) : change<Answer>(...asked))
const together = (seen: Seen) => ({ tasks: Object.keys(seen), seen })
const plan = (tasks: OpenTask[], day: string, refused?: (failure: Failure) => void) =>
  those<DueSet>(tasks.map(({ id }) => id), ['tasks', 'due'], { due: day, ...together(Object.fromEntries(tasks.map(({ id, edit }) => [id, edit]))) }, (answer) => saidOfMany(answer, today.value), refused)
/** A task goes with its subtasks that are still to do: without them, each would stand here alone. */
const drop = (tasks: OpenTask[]) => {
  const all = tasks.flatMap(({ id, edit, steps }) => [{ id, edit }, ...steps])
  return those<StatusSet>(tasks.map(({ id }) => id), ['tasks', 'status'], { status: 'dropped', ...together(Object.fromEntries(all.map(({ id, edit }) => [id, edit]))) }, (answer) => saidOfMany(answer, today.value))
}
const file = (one: Capture, day: string, refused?: (failure: Failure) => void) =>
  changeOf<Sorted>(one.id, ['inbox', 'sort'], { captures: [one.id], as_: 'task', due: day }, (answer) => filed(answer, null), refused)
const remove = (one: Capture) => changeOf<Sorted>(one.id, ['inbox', 'delete'], { captures: [one.id] }, deleted)

// -- its finish -------------------------------------------------------------------------------------
/** Why it can't be finished, while this page knows of something that is left. Else the server says it. */
const waits = computed(() => {
  if (!parts.open.told && !parts.open.failure) return 'What is still open is being asked for'
  const n = known('open')?.to_decide ?? 0
  if (n) return `${number(n)} ${n === 1 ? 'entry is' : 'entries are'} left to plan or drop`
  return lacks('open') ? 'Not all of what is still open could be read' : null
})
const telling = ref<string | null>(null) // of which week
async function look(): Promise<boolean> {
  await ask('done', 'open', 'written', 'failed')
  return !!finished.value
}
followLost(() => !!finished.value, () => (cards.finished.value ?? notes.value)?.box()) // finished, or taken back
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Weekly review{{ nth ? ` · week ${nth}` : '' }}</PageTitle>
        <div class="muted">{{ days }}<template v-if="level !== 'personal'"> · Personal’s are reviewed in Personal</template></div>
        <div v-if="unfinished" class="muted">Week {{ numberOf(unfinished) }} is not finished yet: <RouterLink :to="pageIn(level, 'review', unfinished)">look back at it</RouterLink>.</div>
      </div>
      <KeyButton act="copyUpdate" :unavailable="of ? null : NOT_KNOWN" @press="telling = of!.week">Copy as update…</KeyButton>
      <KeyButton act="previous" :unavailable="before ? null : NOT_KNOWN" @press="toWeek(before!)"><ShapeIcon shape="back" />Previous</KeyButton>
      <KeyButton act="today" :look="isNow ? undefined : 'main'" :unavailable="isNow ? 'This is the current week' : null" @press="router.push(pageIn(level, 'review'))">This week</KeyButton>
      <KeyButton act="next" :unavailable="isNow ? 'This is the current week' : after ? null : NOT_KNOWN" @press="toWeek(after!)">Next<ShapeIcon shape="forward" /></KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <UpdateBox v-if="telling" :path="inLevel(level, 'review', telling, 'update')" @close="telling = null" />
    <div class="week-tiles" role="group" aria-label="The week in numbers">
      <KeyButton v-for="tile in tiles" :key="tile.name" alike look="bare" class="week-tile" @press="go(tile.name)">
        <span class="muted small">{{ tile.title }}</span><b>{{ typeof tile.many === 'number' ? number(tile.many) : tile.many ?? '–' }}</b><span class="muted small"><TimedWords :text="tile.many === null && tile.name !== 'finished' ? noNumber(tile.name) : tile.under" /></span>
      </KeyButton>
    </div>
    <div class="week-parts">
      <div class="week-main">
        <FinishedCard v-if="of && finished" ref="finished" :level="level" :week="of.week" :finished="finished" :goes-on="!of.over" :fixed="stopped" />
        <OpenCard v-else ref="open" :level="level" :week="of?.week ?? ''" :part="parts.open" :today="today" :making="making" :making-of="makingOf" :plan="plan" :file="file" @drop="drop" @remove="remove" />
        <DoneCard ref="done" :level="level" :part="parts.done" :today="today" />
      </div>
      <div class="week-side">
        <PlannedCard v-if="parts.open.is && !finished" :level="level" :planned="parts.open.is.planned" :whole="parts.open.whole" :today="today" />
        <WrittenCard ref="written" :level="level" :part="parts.written" />
        <FailedCard ref="failed" :level="level" :part="parts.failed" />
        <NotesCard v-if="of && !finished" ref="notes" :level="level" :week="of.week" :fixed="stopped" :waits="waits" :look="look" />
      </div>
    </div>
  </section>
</template>
