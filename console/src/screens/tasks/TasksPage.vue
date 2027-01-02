<script setup lang="ts">
// Screen 6: a level's tasks, and personal's read-only beside them. It starts with what is late or
// due today; then every task, on a board or in a list. The page holds them all, so its filters ask
// the server nothing, but for a text, a priority or an initiative: those look at every task there
// ever was.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { type Failure, get, inLevel, post } from '../../api'
import { useAsked } from '../../behind'
import { useChanges } from '../../changes'
import ChoiceRow from '../../components/ChoiceRow.vue'
import DraftLine from '../../components/DraftLine.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelSquare from '../../components/LevelSquare.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { plus, wholeDay } from '../../days'
import { useDraft } from '../../drafts'
import { useFilters } from '../../filters'
import { useFilterKey, useKey } from '../../keys'
import { labelOf, notActive } from '../../levels'
import { attempt } from '../../notices'
import { holds, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { many, number, visible } from '../../text'
import { midnight } from '../../time'
import { useKept } from '../../visits'
import CallBox from '../search/CallBox.vue'
import NextTasks from './NextTasks.vue'
import TaskBoard from './TaskBoard.vue'
import {
  type AnySet, type Counts, DUE_NAMES, fixedAt, type Found, initiativesOf, isClosed, isDue, isLately, isPersonals, PRIORITIES, saidOfMany, saidOfNew,
  saidOfStatus, saidOfUpdate, type Seen, type Status, STATUSES, type StatusSet, type Task, titleOf, type Updated, type What,
} from './tasks'
import TaskTable from './TaskTable.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')

const { filters, filtered: narrowed, pick, clear, one, typing } = useFilters(['priority', 'due', 'initiative', 'personal', 'show'], ['text'])
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const priority = one('priority')
const due = one('due')
const initiative = one('initiative')
const asList = computed(() => filters.value.show === 'list')
const show = (as: 'board' | 'list') => pick({ show: as === 'list' ? 'list' : '' })
useKey(() => 'view', () => void show(asList.value ? 'board' : 'list'), { does: () => (asList.value ? 'Show the board' : 'Show the list') })
const filtered = computed(() => narrowed.value || !!text.value.trim())

/** The columns whose reader asked for all they have. */
const whole = shallowRef<Status[]>([])
useKept('whole', whole)
const everClosed = computed(() => !!(whole.value.some((status) => isClosed({ status })) || filters.value.text || filters.value.priority || filters.value.initiative))
const found = shallowRef<Found | null>(null)
useKept('tasks', found)
const today = ref(midnight())
const hasClosed = ref(false) // whether they were asked for with what is there
const { now, failure } = usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'tasks'), { closed: everClosed.value ? 'all' : null }, signal),
  got: (answer) => {
    today.value = midnight()
    found.value = answer
    hasClosed.value = everClosed.value
  },
  every: () => 10_000,
  key: () => everClosed.value,
})

const tasks = computed(() => found.value?.tasks ?? [])
const withPersonal = computed(() => filters.value.personal !== 'no')
/** What the filters but the due day leave. */
const some = computed(() => {
  const words = wordsOf(text.value)
  return tasks.value.filter((task) =>
    (withPersonal.value || !isPersonals(task)) && holds(titleOf(task), words) && (!priority.value || task.priority === priority.value)
    && (!initiative.value || task.initiative_ids.includes(initiative.value)))
})
/** A subtask that belongs to the initiative itself shows with it. */
const takes = (task: Task, by: string) => (!by && !!initiative.value) || isDue(task, by, today.value)
const seen = computed(() => some.value.filter((task) => takes(task, due.value)))
useAsked({ behind: () => !seen.value.length && everClosed.value && !hasClosed.value, failure: () => failure.value }) // one that was closed may match
/** The initiatives that the tasks belong to; the one that is picked stays while none does. */
const initiatives = computed(() => {
  const all = new Map(tasks.value.flatMap(initiativesOf))
  const { value: picked } = initiative
  if (picked && !all.has(picked)) all.set(picked, 'One that has no task here')
  return [...all].sort(([, a], [, b]) => a.localeCompare(b))
})
const dues = computed(() => DUE_NAMES.map(([value, label]) => ({
  value, label, count: some.value.filter((task) => takes(task, value) && !isClosed(task)).length,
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
  return `${wholeDay(today.value)} · ${many(own, 'open task')} in ${name.value}${theirs ? `, and ${number(theirs)} of Personal’s, read-only here` : ''}.`
})

/** Why nothing in this level can be changed, and why a task can't. */
const stopped = computed(() => notActive(props.level))
const fixed = (task: Task) => fixedAt(props.level, task)
const { change, changeOf, inTurn, making, makingOf } = useChanges(() => props.level, now)
const said = (answer: StatusSet) => saidOfStatus(answer, today.value)
const finish = (task: Task) => changeOf(task.id, ['tasks', 'status'], { status: 'done', tasks: [task.id] }, said)
const later = (task: Task) => {
  const asked = { due: plus(today.value, 1) }
  return changeOf<Updated>(task.id, ['tasks', task.id, 'update'], asked, (answer) => saidOfUpdate(asked, answer, today.value))
}
/** A day that was typed waits its turn, and says itself why it was refused. */
const giveDay = (task: Task, day: string, refused: (failure: Failure) => void) =>
  inTurn<Updated>(['tasks', task.id, 'update'], { due: day }, (answer) => saidOfUpdate({ due: day }, answer, today.value), refused)
const move = (task: Task, to: Status) => inTurn(['tasks', 'status'], { status: to, tasks: [task.id] }, said)
const waitFor = (task: Task, whom: string) => {
  const asked = { waiting_for: whom }
  return inTurn<Updated>(['tasks', task.id, 'update'], asked, (answer) => saidOfUpdate(asked, answer, today.value))
}
/** One status, day or priority for many, as the page has `seen` them. */
const forMany = (what: What, value: string, seen: Seen) => ({ [what]: value, tasks: Object.keys(seen), seen })
async function give(what: What, value: string, seen: Seen): Promise<string[] | null> {
  let left: string[] = []
  const done = await change<AnySet>(['tasks', what], forMany(what, value, seen), (answer) => {
    left = answer.tasks.filter((task) => task.why).map((task) => task.id)
    return saidOfMany(answer, today.value)
  })
  return done ? left : null
}
async function dry(what: What, value: string, seen: Seen): Promise<AnySet | null> {
  let answer: AnySet | null = null
  await attempt(async () => { answer = await post<AnySet>(inLevel(props.level, 'tasks', what), { ...forMany(what, value, seen), dry_run: true }) })
  return answer
}
const moveAll = (late: Task[], day: string) => give('due', day, Object.fromEntries(late.map((task) => [task.id, task.edit])))
const adding = ref(false)
const addButton = useTemplateRef('addButton')
const draft = useDraft(() => ({ level: props.level, save: 'work.create', name: 'a new task' }))
const added = (report: Record<string, unknown>) => saidOfNew(report as unknown as Updated, today.value)
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Tasks</PageTitle>
        <div class="muted">{{ found ? line : `Asking for the tasks of ${name}…` }}</div>
      </div>
      <KeyButton ref="addButton" act="add" look="main" :unavailable="stopped" @press="adding = true">New task…</KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <DraftLine v-if="!adding" :draft="draft" opens="New task" :fixed="stopped" @gone="addButton?.focus()" />
    <template v-if="found">
      <EmptyState v-if="!tasks.length && !older" :title="`No tasks in ${name} yet`">
        <span>A task needs only a title. Add one here, or with <TypedCommand :command="`--tenant ${level} work create &quot;Reply to the DBA&quot; --due fri`" />.</span>
      </EmptyState>
      <template v-else>
        <NextTasks :level="level" :tasks="tasks" :today="today" :fixed="fixed" :making="making" :making-of="makingOf" :give="giveDay" @done="finish" @later="later" @all="moveAll" />
        <div class="row">
          <div class="segments" role="group" aria-label="Show as">
            <KeyButton alike look="segment" :current="!asList" @press="show('board')">Board</KeyButton>
            <KeyButton alike look="segment" :current="asList" @press="show('list')">List</KeyButton>
            <KeyHint act="view" />
          </div>
          <label class="field find">
            <ShapeIcon shape="search" />
            <input ref="textBox" v-model="text" type="search" autocomplete="one-time-code" form="nowhere" aria-label="Find a task" maxlength="200" placeholder="Find a task">
            <KeyHint act="filter" />
          </label>
          <select v-model="priority" aria-label="Priority">
            <option value="">Any priority</option>
            <option v-for="each in PRIORITIES" :key="each" :value="each">{{ each }}</option>
          </select>
          <select v-if="initiatives.length" v-model="initiative" class="of-initiative" aria-label="Initiative">
            <option value="">Any initiative</option>
            <option v-for="[id, called] in initiatives" :key="id" :value="id">{{ called }}</option>
          </select>
          <ChoiceRow v-model="due" name="Due" act="due" :choices="dues" chips />
          <label v-if="inTenant" class="check"><input type="checkbox" :checked="withPersonal" @change="pick({ personal: withPersonal ? 'no' : '' })"><LevelSquare :of="{ name: 'personal', colour: null }" plain />Personal’s</label>
          <KeyButton v-if="filtered" act="clearFilters" @press="clear">Show every task</KeyButton>
        </div>
        <EmptyState v-if="filtered && !seen.length" :title="due === 'late' && !text.trim() && !priority && !initiative ? 'Nothing is late' : 'No task matches these filters'" />
        <TaskTable
          v-else-if="asList" :level="level" :tasks="listed" :today="today" :older="older" :fixed="fixed" :making="making" :give="give" :dry="dry"
          @older="showOlder('done', 'dropped')"
        />
        <TaskBoard
          v-else :level="level" :tasks="seen" :today="today" :counts="counts" :whole="whole" :stopped="stopped" :fixed="fixed" :move="move" :wait-for="waitFor"
          @older="showOlder"
        />
        <p v-if="found.total > found.tasks.length" class="muted small">
          These are the first {{ number(found.tasks.length) }} of {{ number(found.total) }}, with what is to do before what was closed. Find any other with
          <TypedCommand :command="`--tenant ${level} work list --status all --title WORDS`" />.
        </p>
      </template>
    </template>
    <CallBox v-if="adding" :level="level" operation="work.create" title="New task" :filled="{}" :shown="['due', 'priority', 'initiative']" does="Make it" stays :draft="draft" :said="added" :then="now" @done="adding = false" />
  </section>
</template>
