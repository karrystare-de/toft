<script setup lang="ts">
// What is still open, with no day to come and no time block in the schedule: tasks to plan or to drop, and captures that nobody has
// sorted. It is as things are now; of a week before the last one, without what was made after it. A row that was decided is gone from
// here, and the notice of it has its Undo.
//
// A day or a drop is for the tasks whose rows it was pressed for, each as it stood there then: one that
// changed meanwhile is left as it is, and told (`seen`).
import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { Failure } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useKey } from '../../keys'
import { notActive, pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { MOMENT } from '../../moment'
import { inRow } from '../../rows'
import { many, number, visible } from '../../text'
import { openIn } from '../artifacts/address'
import { canBeOther } from '../inbox/sorting'
import type { Capture } from '../inbox/shapes'
import DayBox from '../tasks/DayBox.vue'
import DayPick from '../tasks/DayPick.vue'
import DuePill from '../tasks/DuePill.vue'
import { inOrder, MOST, partOf, titleOf } from '../tasks/tasks'
import PartCard from '../today/PartCard.vue'
import type { OpenTask } from './shapes'
import type { Part } from './week'
import WeekRows from './WeekRows.vue'

const props = defineProps<{
  level: string; week: string; part: Part<'open'>; today: string; making: string | null; makingOf: (id: string) => string | null
  /** Give them a day; what the server refused of one goes to `refused`. */
  plan: (tasks: OpenTask[], day: string, refused?: (failure: Failure) => void) => Promise<boolean>
  /** Make a capture a task of that day. */
  file: (capture: Capture, day: string, refused?: (failure: Failure) => void) => Promise<boolean>
}>()
const emit = defineEmits<{ drop: [tasks: OpenTask[]]; remove: [capture: Capture] }>()

const tasks = computed(() => [...(props.part.is?.tasks ?? [])].sort(inOrder) as OpenTask[])
const captures = computed(() => props.part.is?.captures ?? [])
const fixed = computed(() => notActive(props.level) ?? (tasks.value[0]?.read_only ? 'This level takes no changes now' : null))
const stopped = (id: string) => fixed.value ?? props.makingOf(id)
/** Whether what it says is so now. */
const isNow = computed(() => !props.part.failure && !props.part.old)
const count = computed(() => {
  if (!isNow.value) return ''
  const n = props.part.is?.to_decide ?? 0
  return n ? `${number(n)} to plan or drop` : props.part.whole ? 'all decided' : ''
})
const about = (task: OpenTask) => [
  partOf(task), task.status === 'waiting' && (task.waiting_for ? `waiting for ${visible(task.waiting_for)}` : 'waiting'), task.status === 'in_progress' && 'in progress',
  task.repeats && `repeats ${task.repeats}`, task.steps.length && `with ${many(task.steps.length, 'open subtask')}`,
].filter(Boolean).join(' · ')

// -- several at once
const ticked = ref(new Set<string>())
const chosen = computed(() => tasks.value.filter(({ id }) => ticked.value.has(id)))
watch(tasks, (now) => { ticked.value = new Set(now.map(({ id }) => id).filter((id) => ticked.value.has(id))) })
function tick({ id }: OpenTask): void {
  const now = new Set(ticked.value)
  if (!now.delete(id)) now.add(id)
  ticked.value = now
}
const those = computed(() => chosen.value.slice(0, MOST))
const theirs = computed(() => `The ${chosen.value.length > MOST ? `first ${MOST}` : chosen.value.length === 1 ? 'one' : chosen.value.length} ticked to`)
/** Why they can't be dropped at once: each goes with its subtasks. */
const tooMany = computed(() => (chosen.value.reduce((n, { steps }) => n + 1 + steps.length, 0) > MOST ? `At most ${MOST} at once` : null))
const planThose = (day: string) => void (those.value.length && props.plan(those.value, day))
// The buttons for what is ticked go with the ticks, whoever took those. What was pressed or typed for them is
// for nothing else: all of it has a button of its own, which asks, and takes no press for a moment then.
let wentAt = -Infinity
watch(() => chosen.value.length, (now, was) => { if (was && !now) wentAt = performance.now() })
const all = computed(() => `${tasks.value.length > MOST ? 'the first' : 'all'} ${number(Math.min(tasks.value.length, MOST))}`)
function askAll(): void {
  if (performance.now() - wentAt < MOMENT) return
  const its = tasks.value.slice(0, MOST) // those there are as it is pressed, not those that come while it asks
  asked.value = { of: `all of ${props.week}`, called: `the day of ${all.value} tasks`, title: `Give ${all.value} tasks a day`, note: 'Each task that is left to plan or to drop, also those that the list does not show.', give: (day, refused) => props.plan(its, day, refused) }
}

// -- one of them
const asked = shallowRef<{ of: string; called: string; title: string; note?: string; give: (day: string, refused: (failure: Failure) => void) => Promise<boolean> } | null>(null)
const askDay = (task: OpenTask) => { asked.value = { of: task.id, called: `the day of “${titleOf(task)}”`, title: `Give “${titleOf(task)}” a day`, give: (day, refused) => props.plan([task], day, refused) } }
const askTaskDay = (one: Capture) => { asked.value = { of: one.id, called: `the day of “${visible(one.name)}”`, title: `Make “${visible(one.name)}” a task for a day`, give: (day, refused) => props.file(one, day, refused) } }
const [giveDay, drop, remove] = [inRow('giveDay'), inRow('drop'), inRow('remove')]
useKey(() => 'giveDay', giveDay.press, giveDay)
useKey(() => 'drop', drop.press, drop)
useKey(() => 'remove', remove.press, remove) // of a capture
const card = useTemplateRef('card')
defineExpose({ box: () => card.value?.box })
</script>

<template>
  <PartCard ref="card" :part="part" title="Still open" :count="count" rows="open">
    <p v-if="tasks.length" class="muted small">Plan each for a day, or drop it. A time block in the schedule that is about it plans it too.</p>
    <div v-if="tasks.length > 1 && !fixed" class="row tight week-several" role="group" aria-label="Several at once">
      <template v-if="chosen.length">
        <span class="muted small" role="status">{{ theirs }}</span>
        <DayPick :label="theirs" :unavailable="making" @pick="planThose" @enter="planThose" />
        <KeyButton alike small :unavailable="making ?? tooMany" @press="emit('drop', chosen)">Drop {{ chosen.length === 1 ? 'it' : 'them' }}</KeyButton>
      </template>
      <template v-else>
        <span class="muted small" role="status">Tick some to plan or drop them together, or</span>
        <KeyButton alike small :unavailable="making" @press="askAll">Give {{ all }} a day…</KeyButton>
      </template>
    </div>
    <WeekRows :rows="tasks" name="open">
      <template #default="{ row: task }">
        <div :key="task.id" class="week-row" :data-row="task.id">
          <input v-if="tasks.length > 1" type="checkbox" :checked="ticked.has(task.id)" :disabled="!!fixed" :title="fixed ?? undefined" :aria-label="`Select ${titleOf(task)}`" @change="tick(task)">
          <div class="grow">
            <RouterLink class="plain strong" :to="openIn(level, { id: task.id, type: 'task' })">{{ titleOf(task) }}</RouterLink>
            <div v-if="about(task)" class="muted small">{{ about(task) }}</div>
          </div>
          <DuePill :task="task" :today="today" />
          <KeyButton in-row="giveDay" small :unavailable="stopped(task.id)" @press="askDay(task)">Plan…<span class="hidden">: give {{ titleOf(task) }} a day</span></KeyButton>
          <KeyButton in-row="drop" small :unavailable="stopped(task.id)" @press="emit('drop', [task])">Drop <span class="hidden">{{ titleOf(task) }}</span></KeyButton>
        </div>
      </template>
    </WeekRows>
    <section v-if="captures.length" class="week-list" tabindex="-1" aria-label="Not sorted yet" data-rows="captures">
      <div class="row tight week-sub"><h3 class="grow">Not sorted yet</h3><RouterLink class="button small" :to="asItIs(pageIn(level, 'inbox'))">Sort them in the Inbox</RouterLink></div>
      <WeekRows :rows="captures" name="captures">
        <template #default="{ row: one }">
          <div :key="one.id" class="week-row" :data-row="one.id" data-del="row">
            <div class="grow">
              <RouterLink class="plain strong" :to="openIn(level, { ...one, status: 'active' })">{{ visible(one.name) }}</RouterLink>
              <div class="muted small">{{ visible(one.kind) }}, captured <TimeOf :at="one.captured" /></div>
            </div>
            <KeyButton in-row="giveDay" small :unavailable="canBeOther(one) ? stopped(one.id) : 'A file stays a file: sort it in the Inbox'" @press="askTaskDay(one)">Plan…<span class="hidden">: make {{ visible(one.name) }} a task for a day</span></KeyButton>
            <KeyButton in-row="remove" small :unavailable="stopped(one.id)" @press="emit('remove', one)">Delete <span class="hidden">{{ visible(one.name) }}</span></KeyButton>
          </div>
        </template>
      </WeekRows>
    </section>
    <p v-if="part.is?.unlisted" class="small">{{ many(part.is.unlisted, 'task') }} of which a half is lost {{ part.is.unlisted === 1 ? 'counts' : 'count' }} too, and {{ part.is.unlisted === 1 ? 'has' : 'have' }} no row here. This brings {{ part.is.unlisted === 1 ? 'it' : 'them' }} back: <TypedCommand :command="`--tenant ${level} work doctor --repair`" /></p>
    <p v-if="part.is?.later" class="muted small">What was made after this week is not here ({{ part.is.later.toLocaleString('en') }}): it is in a later week’s review.</p>
    <p v-if="part.is?.to_decide === 0 && isNow && part.whole" class="muted">Nothing is left to plan or to drop.</p>
    <DayBox v-if="asked" :level="level" :of="asked.of" :called="asked.called" :title="asked.title" :give="asked.give" @close="asked = null"><p v-if="asked.note" class="muted small">{{ asked.note }}</p></DayBox>
  </PartCard>
</template>
