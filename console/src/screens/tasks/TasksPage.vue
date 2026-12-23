<script setup lang="ts">
// Screen 6: a level's tasks, and personal's read-only beside them. It starts with what is late or
// due today; then every task, on a board or in a list. The page holds them all, so its filters ask
// the server nothing, but for a text or a priority: those look at every task there ever was.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { get, inLevel, post } from '../../api'
import { useChanges } from '../../changes'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { plus, wholeDay } from '../../days'
import { useFilters } from '../../filters'
import { useKey } from '../../keys'
import { labelOf, notActive } from '../../levels'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { midnight } from '../../time'
import { useKept } from '../../visits'
import CallBox from '../search/CallBox.vue'
import NextTasks from './NextTasks.vue'
import TaskBoard from './TaskBoard.vue'
import {
  type Counts, DUE_NAMES, type Found, isClosed, isDue, isLately, many, PRIORITIES, saidOfNew, saidOfStatus, saidOfUpdate, type Status, STATUSES, type StatusSet, type Task, titleOf,
  type Updated,
} from './tasks'
import TaskTable from './TaskTable.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')

const { filters, pick, one, typing } = useFilters(['text', 'priority', 'due', 'personal', 'show'] as const)
const text = typing('text')
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())
const priority = one('priority')
const due = one('due')
const asList = computed(() => filters.value.show === 'list')
const show = (as: 'board' | 'list') => pick({ show: as === 'list' ? 'list' : '' })
useKey(() => 'Alt+B', () => void show(asList.value ? 'board' : 'list'))
const filtered = computed(() => !!(text.value.trim() || priority.value || due.value))
function clear(): void {
  text.value = ''
  void pick({ text: '', priority: '', due: '' })
}

/** The columns whose reader asked for all they have. */
const whole = shallowRef<Status[]>([])
useKept('whole', whole)
const everClosed = computed(() => !!(whole.value.some((status) => isClosed({ status })) || filters.value.text || filters.value.priority))
const found = shallowRef<Found | null>(null)
useKept('tasks', found)
const today = ref(midnight())
const { now } = usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'tasks'), { closed: everClosed.value ? 'all' : null }, signal),
  got: (answer) => {
    today.value = midnight()
    found.value = answer
  },
  every: () => 10_000,
  key: () => everClosed.value,
})

const tasks = computed(() => found.value?.tasks ?? [])
const withPersonal = computed(() => filters.value.personal !== 'no')
/** What the filters but the due day leave. */
const some = computed(() => {
  const words = text.value.trim().toLowerCase()
  return tasks.value.filter((task) =>
    (withPersonal.value || !task.read_only) && (!words || titleOf(task).toLowerCase().includes(words)) && (!priority.value || task.priority === priority.value))
})
const seen = computed(() => some.value.filter((task) => isDue(task, due.value, today.value)))
const dues = computed(() => DUE_NAMES.map(([value, label]) => ({
  value, label, count: some.value.filter((task) => isDue(task, value, today.value) && !isClosed(task)).length,
})))
/** Of the tasks that show, how many there are of each status, however long ago they were closed. */
const counts = computed((): Counts | null => {
  const of = Object.entries(found.value?.counts ?? {}).filter(([level]) => withPersonal.value || level === props.level)
  if (filtered.value || !found.value) return null
  return Object.fromEntries([...STATUSES, 'late', 'today'].map((status) =>
    [status, of.reduce((sum, [, each]) => sum + each[status as Status], 0)])) as Counts
})
/** The list shows those closed of late, as the board does, until its reader asks for the others. */
const listed = computed(() => seen.value.filter((task) => filtered.value || isLately(task) || whole.value.includes(task.status)))
const older = computed(() => (counts.value ? Math.max(0, STATUSES.reduce((sum, status) => sum + (counts.value?.[status] ?? 0), 0) - listed.value.length) : 0))
const showOlder = (...statuses: Status[]) => { whole.value = [...new Set([...whole.value, ...statuses])] }

const line = computed(() => {
  const left = (of: Counts | undefined) => (of ? of.open + of.in_progress + of.waiting : 0)
  const own = left(found.value?.counts[props.level])
  const theirs = inTenant.value ? left(found.value?.counts.personal) : 0
  return `${wholeDay(today.value)} · ${many(own, 'open task')} in ${name.value}${theirs ? `, and ${theirs.toLocaleString('en')} of Personal’s, read-only here` : ''}.`
})

/** Why nothing in this level can be changed, and why nothing of a task can. */
const stopped = computed(() => notActive(props.level))
const fixed = (task: Task) => (task.read_only ? `Personal’s is read-only in ${name.value}: open it in Personal` : stopped.value)
const { change, inTurn, making } = useChanges(() => props.level, now)
const said = (answer: StatusSet) => saidOfStatus(answer, today.value)
const finish = (task: Task) => change(['tasks', 'status'], { status: 'done', tasks: [task.id] }, said)
const later = (task: Task) => {
  const asked = { due: plus(today.value, 1) }
  return change<Updated>(['tasks', task.id, 'update'], asked, (answer) => saidOfUpdate(asked, answer, today.value))
}
const move = (task: Task, to: Status) => inTurn(['tasks', 'status'], { status: to, tasks: [task.id] }, said)
const waitFor = (task: Task, whom: string) => {
  const asked = { waiting_for: whom }
  return inTurn<Updated>(['tasks', task.id, 'update'], asked, (answer) => saidOfUpdate(asked, answer, today.value))
}
const set = (ids: string[], to: Status) => change(['tasks', 'status'], { status: to, tasks: ids }, said)
async function dry(ids: string[], to: Status): Promise<StatusSet | null> {
  let answer: StatusSet | null = null
  await attempt(async () => (answer = await post<StatusSet>(inLevel(props.level, 'tasks', 'status'), { status: to, tasks: ids, dry_run: true })))
  return answer
}
const adding = ref(false)
const added = (report: Record<string, unknown>) => saidOfNew(report as unknown as Updated, today.value)
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Tasks</h1>
        <div class="muted">{{ found ? line : `Asking for the tasks of ${name}…` }}</div>
      </div>
      <KeyButton keys="Alt+N" look="main" :unavailable="stopped" @press="adding = true">New task…</KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <template v-if="found">
      <EmptyState v-if="!tasks.length && !older" :title="`No tasks in ${name} yet`">
        <span>A task needs only a title. Add one here, or with <TypedCommand :command="`--tenant ${level} work create &quot;Reply to the DBA&quot; --due fri`" />.</span>
      </EmptyState>
      <template v-else>
        <NextTasks :level="level" :tasks="tasks" :today="today" :fixed="fixed" :making="making" @done="finish" @later="later" />
        <div class="row">
          <div class="segments" role="group" aria-label="Show as">
            <KeyButton alike look="segment" :current="!asList" @press="show('board')">Board</KeyButton>
            <KeyButton alike look="segment" :current="asList" @press="show('list')">List</KeyButton>
            <KeyHint keys="Alt+B" />
          </div>
          <label class="field find">
            <ShapeIcon shape="search" />
            <input ref="textBox" v-model="text" type="search" aria-label="Find a task" maxlength="200" placeholder="Find a task">
            <KeyHint keys="Alt+Q" />
          </label>
          <select v-model="priority" aria-label="Priority">
            <option value="">Any priority</option>
            <option v-for="each in PRIORITIES" :key="each" :value="each">{{ each }}</option>
          </select>
          <ChoiceRow v-model="due" name="Due" keys="Alt+U" :choices="dues" chips />
          <label v-if="inTenant" class="check"><input type="checkbox" :checked="withPersonal" @change="pick({ personal: withPersonal ? 'no' : '' })"><span class="level-dot personal" />Personal’s</label>
          <KeyButton v-if="filtered" keys="Alt+X" @press="clear">Show every task</KeyButton>
        </div>
        <EmptyState v-if="filtered && !seen.length" :title="due === 'late' && !text.trim() && !priority ? 'Nothing is late.' : 'No task matches these filters.'" />
        <TaskTable
          v-else-if="asList" :level="level" :tasks="listed" :today="today" :older="older" :fixed="fixed" :making="making" :set="set" :dry="dry"
          @older="showOlder('done', 'dropped')"
        />
        <TaskBoard
          v-else :level="level" :tasks="seen" :today="today" :counts="counts" :whole="whole" :stopped="stopped" :fixed="fixed" :move="move" :wait-for="waitFor"
          @older="showOlder"
        />
        <p v-if="found.total > found.tasks.length" class="muted small">
          These are the first {{ found.tasks.length.toLocaleString('en') }} of {{ found.total.toLocaleString('en') }}, with what is to do before what was closed. Find any other with
          <TypedCommand :command="`--tenant ${level} work list --status all --title WORDS`" />.
        </p>
      </template>
    </template>
    <CallBox v-if="adding" :level="level" operation="work.create" :filled="{}" :shown="['due', 'priority']" :said="added" :then="now" @done="adding = false" />
  </section>
</template>
