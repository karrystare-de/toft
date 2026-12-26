<script setup lang="ts">
// Screen 5, the weekly review: what got done in a week, what is still open and is planned or dropped
// here, what was written and what failed. Looking at it makes nothing and is no run. Each part is asked
// for by itself (`week.ts`). It has no list of what a tenant does not own: Personal's are reviewed there.
import { computed, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import type { Failure } from '../../api'
import { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { plus, shortDay, weekOf } from '../../days'
import { notActive, pageIn } from '../../levels'
import { toRow } from '../../rows'
import { useTitle } from '../../title'
import type { Capture, Sorted } from '../inbox/shapes'
import { deleted, filed } from '../inbox/sorting'
import { type DueSet, many, saidOfMany, type Seen, type StatusSet } from '../tasks/tasks'
import DoneCard from './DoneCard.vue'
import FailedCard from './FailedCard.vue'
import OpenCard from './OpenCard.vue'
import PlannedCard from './PlannedCard.vue'
import type { Name, OpenTask } from './shapes'
import { type Part, useWeek } from './week'
import WrittenCard from './WrittenCard.vue'

const props = defineProps<{ level: string; week?: string }>()
const { level } = props // the page is made anew for each, and for each week
const router = useRouter()
const { week: of, today, parts, ask } = useWeek(level, props.week ?? 'this')
const stopped = computed(() => notActive(level))

// -- which week -----------------------------------------------------------------------------------
const number = computed(() => (of.value ? weekOf(of.value.first).week : null))
useTitle(() => (number.value ? `Weekly review, week ${number.value}` : null))
const days = computed(() => (of.value ? `${shortDay(of.value.first, today.value)} to ${shortDay(of.value.last, today.value)}${of.value.over ? '' : ', so far'}` : 'asking…'))
const NOT_KNOWN = 'It is not known yet which week this is'
const beside = (days: number) => (of.value ? weekOf(plus(of.value.first, days)).name : null)
const before = computed(() => beside(-7))
const after = computed(() => beside(7))
const isNow = computed(() => !!of.value && !of.value.over)
function toWeek(name: string): void {
  const isThis = !!today.value && weekOf(today.value).name === name
  void router.push(isThis ? pageIn(level, 'review') : pageIn(level, 'review', name))
}

// -- the four numbers, each the way to its list -----------------------------------------------------
const cards = { done: useTemplateRef('done'), open: useTemplateRef('open'), written: useTemplateRef('written'), failed: useTemplateRef('failed') }
/** What a part says now: one that can't be asked again is not known, whatever it said before. */
const known = <N extends Name>(name: N) => (parts[name].failure ? null : (parts[name] as Part<N>).is)
const tiles = computed((): { name: Name; title: string; many: number | null; under: string }[] => {
  const [done, left, written, failed] = [known('done'), known('open'), known('written'), known('failed')]
  return [
    { name: 'done', title: 'Done', many: done?.total ?? null, under: done?.dropped ? `and ${done.dropped.toLocaleString('en')} dropped` : 'tasks' },
    { name: 'open', title: 'Still open', many: left?.to_decide ?? null, under: left?.to_decide ? 'to plan or drop' : 'all decided' },
    { name: 'written', title: 'Written', many: written?.total ?? null, under: written?.logs.length ? `and ${many(written.logs.length, 'daily log')}` : 'documents' },
    { name: 'failed', title: 'Failed', many: failed?.total ?? null, under: failed?.total ? (failed.still ? `${failed.still.toLocaleString('en')} not run well since` : 'all ran well since') : 'runs' },
  ]
})
const go = (name: Name) => void toRow(cards[name].value?.box() ?? null)

// -- what is decided: each is one change, with one Undo ---------------------------------------------
const { change, making } = useChanges(() => level, () => ask('open', 'done'))
const together = (seen: Seen) => ({ tasks: Object.keys(seen), seen })
const plan = (tasks: OpenTask[], day: string, refused?: (failure: Failure) => void) =>
  change<DueSet>(['tasks', 'due'], { due: day, ...together(Object.fromEntries(tasks.map(({ id, edit }) => [id, edit]))) }, (answer) => saidOfMany(answer, today.value), refused)
/** A task goes with its subtasks that are still to do: without them, each would stand here alone. */
const drop = (tasks: OpenTask[]) => {
  const all = tasks.flatMap(({ id, edit, steps }) => [{ id, edit }, ...steps])
  return change<StatusSet>(['tasks', 'status'], { status: 'dropped', ...together(Object.fromEntries(all.map(({ id, edit }) => [id, edit]))) }, (answer) => saidOfMany(answer, today.value))
}
const file = (one: Capture, day: string, refused?: (failure: Failure) => void) =>
  change<Sorted>(['inbox', 'sort'], { captures: [one.id], as_: 'task', due: day }, (answer) => filed(answer, null), refused)
const remove = (one: Capture) => change<Sorted>(['inbox', 'delete'], { captures: [one.id] }, deleted)
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Weekly review{{ number ? ` · week ${number}` : '' }}</h1>
        <div class="muted">{{ days }}<template v-if="level !== 'personal'"> · Personal’s are reviewed in Personal</template></div>
      </div>
      <KeyButton act="previous" :unavailable="before ? null : NOT_KNOWN" @press="toWeek(before!)"><ShapeIcon shape="back" />Previous</KeyButton>
      <KeyButton act="today" :look="isNow ? undefined : 'main'" :unavailable="isNow ? 'This is the current week' : null" @press="router.push(pageIn(level, 'review'))">This week</KeyButton>
      <KeyButton act="next" :unavailable="isNow ? 'This is the current week' : after ? null : NOT_KNOWN" @press="toWeek(after!)">Next<ShapeIcon shape="forward" /></KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <div class="week-tiles" role="group" aria-label="The week in numbers">
      <KeyButton v-for="tile in tiles" :key="tile.name" alike look="bare" class="week-tile" @press="go(tile.name)">
        <span class="muted small">{{ tile.title }}</span><b>{{ tile.many?.toLocaleString('en') ?? '–' }}</b><span class="muted small">{{ tile.many === null ? (parts[tile.name].failure ? 'not known' : 'asking…') : tile.under }}</span>
      </KeyButton>
    </div>
    <div class="week-parts">
      <div class="week-main">
        <OpenCard ref="open" :level="level" :part="parts.open" :today="today" :making="making" :plan="plan" :file="file" @drop="drop" @remove="remove" />
        <DoneCard ref="done" :level="level" :part="parts.done" :today="today" />
      </div>
      <div class="week-side">
        <PlannedCard v-if="parts.open.is" :level="level" :planned="parts.open.is.planned" :today="today" />
        <WrittenCard ref="written" :level="level" :part="parts.written" />
        <FailedCard ref="failed" :level="level" :part="parts.failed" />
      </div>
    </div>
  </section>
</template>
