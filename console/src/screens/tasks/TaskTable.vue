<script setup lang="ts">
// The tasks as a list, and one status, day or priority for several of them: what it would change is
// asked of the server, which changes nothing then.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { useKept } from '../../visits'
import DayPick from './DayPick.vue'
import {
  type AnySet, dueText, inInitiatives, inOrder, isClosed, isPersonals, kindOf, lower, many, MOST, partOf, PRIORITIES, type Priority, saidOfOne, type Seen, type Status,
  STATUSES, type Task, titleOf, type What,
} from './tasks'
import TaskPill from './TaskPill.vue'

const props = defineProps<{
  level: string; tasks: Task[]; today: string
  /** How many more were closed before those it holds. */
  older: number
  fixed: (task: Task) => string | null
  making: string | null
  /** Give several one status, day or priority: the ids of those that were left as they are, null
   * when it was not done. `dry`: say what it would change. */
  give: (what: What, value: string, seen: Seen) => Promise<string[] | null>
  dry: (what: What, value: string, seen: Seen) => Promise<AnySet | null>
}>()
const emit = defineEmits<{ older: [] }>()
const ROWS = 200 // at first

const all = computed(() => [...props.tasks].sort(inOrder))
const most = shallowRef(ROWS)
useKept('most', most)
const rows = computed(() => all.value.slice(0, most.value))
/** Each with its `edit` as it was when it was ticked: one that changed since is told, and left. One
 * that a filter hides, or that is behind the rows that show, stays ticked; a change is for those
 * that show. */
const picked = ref(new Map<string, number>())
const can = computed(() => rows.value.filter((task) => !props.fixed(task)))
const chosen = computed(() => can.value.filter((task) => picked.value.has(task.id)))
const hidden = computed(() => picked.value.size - chosen.value.length)
const what = ref<What>('status')
const to = ref<Record<What, string>>({ status: 'waiting' satisfies Status, due: '', priority: 'high' satisfies Priority })
const value = computed(() => to.value[what.value])
/** Those it can change, as far as the page knows: what is typed as a day only the server reads. */
const will = computed(() => chosen.value.filter((task) => {
  if (what.value === 'status') return task.status !== value.value
  return !!value.value && !isClosed(task) && (what.value === 'due' || task.priority !== value.value)
}))
const said = shallowRef<AnySet | null>(null)
let question = 0 // what an answer is to: it says nothing of others picked since
function changed(): void {
  question += 1
  said.value = null
}
onBeforeUnmount(changed)
function set(value: string): void {
  to.value[what.value] = value
  changed()
}
function turnTo(other: What): void {
  what.value = other
  changed()
}
function pick(task: Task): void {
  if (!picked.value.delete(task.id)) picked.value.set(task.id, task.edit)
  changed()
}
const isAll = computed(() => !!can.value.length && chosen.value.length === can.value.length)
function pickAll(): void {
  const [all, now] = [isAll.value, new Map(picked.value)]
  for (const task of can.value) {
    if (all) now.delete(task.id)
    else now.set(task.id, task.edit)
  }
  picked.value = now
  changed()
}
const allBox = useTemplateRef('allBox')
function none(): void {
  picked.value = new Map()
  changed()
  allBox.value?.focus()
}
const seen = (tasks: Task[]): Seen => Object.fromEntries(tasks.map((task) => [task.id, picked.value.get(task.id) ?? task.edit]))
async function ask(): Promise<void> {
  changed()
  const mine = question
  const answer = await props.dry(what.value, value.value, seen(chosen.value))
  if (mine === question) said.value = answer
}
/** Those that were left as they are stay ticked, as they are now: the notice says why. */
async function go(): Promise<void> {
  if (stopped.value) return
  const those = chosen.value.map((task) => task.id)
  const left = await props.give(what.value, value.value, seen(will.value))
  if (!left) return
  await nextTick()
  const now = new Map(picked.value)
  those.forEach((id) => now.delete(id))
  all.value.filter((task) => left.includes(task.id) && !isClosed(task) && !props.fixed(task)).forEach((task) => now.set(task.id, task.edit))
  picked.value = now
  changed()
  if (!chosen.value.length) allBox.value?.focus() // the button goes with what was picked
}
/** How many it would change: the server's own word, once it was asked. */
const count = computed(() => said.value?.changed ?? will.value.length)
const why = computed(() => {
  if (chosen.value.length > MOST) return `At most ${MOST} at once`
  return value.value ? null : 'Say which day first'
})
const stopped = computed(() => {
  if (why.value ?? props.making) return why.value ?? props.making
  if (count.value) return null
  if (said.value) return 'None of them would change'
  if (what.value === 'due' || chosen.value.every(isClosed)) return 'Each is done or dropped: it takes no day and no priority'
  return `Each is ${what.value === 'status' ? lower(value.value as Status) : value.value} already`
})
const about = (task: Task) => [
  partOf(task), inInitiatives(task),
  task.subtasks && `${task.subtasks_done} of ${task.subtasks} subtasks done`,
  task.status === 'waiting' && task.waiting_for && `for ${visible(task.waiting_for)}`,
].filter(Boolean).join(' · ')
</script>

<template>
  <div class="stack" tabindex="-1" role="group" aria-label="List" data-rows="tasks">
    <section v-if="chosen.length" class="card picked" aria-label="Change several">
      <div class="row">
        <b role="status">{{ many(chosen.length, 'task') }} selected</b>
        <span v-if="hidden" class="muted small">{{ hidden }} more {{ hidden === 1 ? 'stays ticked, but does not show: it is' : 'stay ticked, but do not show: they are' }} not changed.</span>
        <div class="segments" role="group" aria-label="What to set">
          <KeyButton alike small look="segment" :current="what === 'status'" @press="turnTo('status')">Status</KeyButton>
          <KeyButton alike small look="segment" :current="what === 'due'" @press="turnTo('due')">Day</KeyButton>
          <KeyButton alike small look="segment" :current="what === 'priority'" @press="turnTo('priority')">Priority</KeyButton>
        </div>
        <DayPick v-if="what === 'due'" class="to-set" label="Set the day to" :unavailable="null" :picked="value" none @pick="set" @type="set" @enter="go" />
        <label v-else-if="what === 'status'" class="row tight to-set">Set the status to
          <select :value="value" @change="set(($event.target as HTMLSelectElement).value)"><option v-for="status in STATUSES" :key="status" :value="status">{{ lower(status) }}</option></select>
        </label>
        <label v-else class="row tight to-set">Set the priority to
          <select :value="value" @change="set(($event.target as HTMLSelectElement).value)"><option v-for="each in PRIORITIES" :key="each" :value="each">{{ each }}</option></select>
        </label>
      </div>
      <div class="row">
        <KeyButton act="dryRun" :unavailable="why" @press="ask">See what would change</KeyButton>
        <KeyButton act="setPicked" look="main" :unavailable="stopped" @press="go">Change {{ many(count, 'task') }}</KeyButton>
        <KeyButton act="pickNone" @press="none">Select none</KeyButton>
      </div>
      <div v-if="said" class="stack" role="status">
        <div>
          <span class="pill is-dry_run">dry run</span>{{ ' ' }}
          <b>{{ many(said.changed, 'task') }} would change{{ said.unchanged + said.left ? `, ${said.unchanged + said.left} would not` : '' }}.</b> Nothing is changed yet.
        </div>
        <ul class="would">
          <li v-for="one in said.tasks" :key="one.id"><span>{{ one.title === null ? 'One that is gone' : titleOf({ id: one.id, title: one.title }) }}</span><span :class="{ muted: !one.changes }">{{ saidOfOne(one, today) }}</span></li>
        </ul>
      </div>
    </section>
    <div class="scroll">
      <table class="tasks">
        <thead>
          <tr>
            <th scope="col" class="tick"><input ref="allBox" type="checkbox" :checked="isAll" :disabled="!can.length" aria-label="Select every task shown" @change="pickAll"></th>
            <th scope="col">Task</th><th scope="col">Status</th><th scope="col">Due</th><th scope="col">Priority</th><th scope="col">Repeats</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="task in rows" :key="task.id" :data-row="task.id">
            <td class="tick"><input type="checkbox" :checked="picked.has(task.id) && !fixed(task)" :disabled="!!fixed(task)" :title="fixed(task) ?? undefined" :aria-label="`Select ${titleOf(task)}`" @change="pick(task)"></td>
            <td>
              <div class="named">
                <LevelDot :personal="task.level === 'personal'" :read-only="isPersonals(task)" />
                <RouterLink class="strong" :to="pageIn(level, 'tasks', task.id)">{{ titleOf(task) }}</RouterLink>
                <span v-if="task.unsorted" class="pill is-quiet">unsorted</span>
              </div>
              <div v-if="about(task)" class="muted under">{{ about(task) }}</div>
            </td>
            <td><TaskPill :status="task.status" /></td>
            <td :class="{ high: kindOf(task, today) === 'late', muted: !task.due }">{{ dueText(task, today) }}</td>
            <td>{{ task.priority }}</td>
            <td>{{ task.repeats ?? '–' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="row small muted">
      <span class="grow"><span data-rest>{{ rows.length < all.length ? `The first ${many(rows.length, 'task')} of ${all.length.toLocaleString('en')}.` : `${many(rows.length, 'task')} shown.` }}</span> Subtasks show under their task’s page, and here when they have a due date you filter by.</span>
      <KeyButton v-if="rows.length < all.length" alike small @press="most += ROWS">Show more</KeyButton>
      <KeyButton v-else-if="older > 0" alike small @press="emit('older')">Show {{ older.toLocaleString('en') }} closed before</KeyButton>
    </div>
  </div>
</template>
