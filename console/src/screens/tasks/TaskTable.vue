<script setup lang="ts">
// The tasks as a list, and one status for several of them: what it would change is asked of the
// server, which changes nothing then.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { near } from '../../days'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { useTaskFocus } from './focus'
import { dueText, inInitiatives, inOrder, isPersonals, kindOf, lower, many, partOf, type Status, STATUSES, type StatusSet, type Task, titleOf } from './tasks'
import TaskPill from './TaskPill.vue'

const props = defineProps<{
  level: string; tasks: Task[]; today: string
  /** How many more were closed before those it holds. */
  older: number
  fixed: (task: Task) => string | null
  making: string | null
  /** Give several one status; `dry`: say what it would change. */
  set: (ids: string[], to: Status) => Promise<boolean>
  dry: (ids: string[], to: Status) => Promise<StatusSet | null>
}>()
const emit = defineEmits<{ older: [] }>()
const ROWS = 200 // at first
const MOST = 500 // that one call takes

const all = computed(() => [...props.tasks].sort(inOrder))
const most = ref(ROWS)
const rows = computed(() => all.value.slice(0, most.value))
const picked = ref(new Set<string>())
const can = computed(() => rows.value.filter((task) => !props.fixed(task)))
const chosen = computed(() => can.value.filter((task) => picked.value.has(task.id)))
const to = ref<Status>('waiting')
const will = computed(() => chosen.value.filter((task) => task.status !== to.value))
const said = shallowRef<StatusSet | null>(null)
let question = 0 // what an answer is to: it says nothing of others picked since
function changed(): void {
  question += 1
  said.value = null
}
onBeforeUnmount(changed)
function pick(task: Task): void {
  if (!picked.value.delete(task.id)) picked.value.add(task.id)
  changed()
}
const isAll = computed(() => !!can.value.length && chosen.value.length === can.value.length)
function pickAll(): void {
  picked.value = new Set(isAll.value ? [] : can.value.map((task) => task.id))
  changed()
}
const box = useTemplateRef('box')
const allBox = useTemplateRef('allBox')
function none(): void {
  picked.value = new Set()
  changed()
  allBox.value?.focus() // the button goes with what was picked
}
const ids = () => chosen.value.map((task) => task.id)
async function ask(): Promise<void> {
  changed()
  const mine = question
  const answer = await props.dry(ids(), to.value)
  if (mine === question) said.value = answer
}
async function go(): Promise<void> {
  if (await props.set(will.value.map((task) => task.id), to.value)) none()
}
const why = computed(() => (chosen.value.length > MOST ? `At most ${MOST} at once` : props.making))
const whatOf = (one: StatusSet['tasks'][number]) =>
  (one.changes
    ? `${lower(one.was)} → ${lower(one.status)}${one.next_due ? `, and makes the next one, due ${near(one.next_due, props.today)}` : ''}`
    : `stays: it is ${lower(one.status)} already`)
const about = (task: Task) => [
  partOf(task), inInitiatives(task),
  task.subtasks && `${task.subtasks_done} of ${task.subtasks} subtasks done`,
  task.status === 'waiting' && task.waiting_for && `for ${visible(task.waiting_for)}`,
].filter(Boolean).join(' · ')
useTaskFocus(() => box.value)
</script>

<template>
  <div ref="box" class="stack" tabindex="-1" role="group" aria-label="List">
    <section v-if="chosen.length" class="card picked" aria-label="Change several">
      <div class="row">
        <b role="status">{{ many(chosen.length, 'task') }} selected</b>
        <label class="row tight">Set the status to
          <select v-model="to" @change="changed"><option v-for="status in STATUSES" :key="status" :value="status">{{ lower(status) }}</option></select>
        </label>
        <KeyButton keys="Alt+W" :unavailable="chosen.length > MOST ? why : null" @press="ask">See what would change</KeyButton>
        <KeyButton keys="Alt+M" look="main" :unavailable="will.length ? why : `Each is ${lower(to)} already`" @press="go">Change {{ many(will.length, 'task') }}</KeyButton>
        <KeyButton keys="Alt+S" @press="none">Select none</KeyButton>
      </div>
      <div v-if="said" class="stack" role="status">
        <div>
          <span class="pill is-dry_run">dry run</span>{{ ' ' }}
          <b>{{ many(said.changed, 'task') }} would change{{ said.unchanged ? `, ${said.unchanged} would not` : '' }}.</b> Nothing is changed yet.
        </div>
        <ul class="would">
          <li v-for="one in said.tasks" :key="one.id"><span>{{ titleOf(one) }}</span><span :class="{ muted: !one.changes }">{{ whatOf(one) }}</span></li>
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
          <tr v-for="task in rows" :key="task.id" :data-task="task.id">
            <td class="tick"><input type="checkbox" :checked="picked.has(task.id) && !fixed(task)" :disabled="!!fixed(task)" :title="fixed(task) ?? undefined" :aria-label="`Select ${titleOf(task)}`" @change="pick(task)"></td>
            <td>
              <div class="named">
                <LevelDot :personal="task.level === 'personal'" :read-only="isPersonals(task)" />
                <RouterLink class="strong" :to="pageIn(level, 'tasks', task.id)">{{ titleOf(task) }}</RouterLink>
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
      <span class="grow">{{ rows.length < all.length ? `The first ${many(rows.length, 'task')} of ${all.length.toLocaleString('en')}.` : `${many(rows.length, 'task')} shown.` }} Subtasks show under their task’s page, and here when they have a due date you filter by.</span>
      <KeyButton v-if="rows.length < all.length" alike small @press="most += ROWS">Show more</KeyButton>
      <KeyButton v-else-if="older > 0" alike small @press="emit('older')">Show {{ older.toLocaleString('en') }} closed before</KeyButton>
    </div>
  </div>
</template>
