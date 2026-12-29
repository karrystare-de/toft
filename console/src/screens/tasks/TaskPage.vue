<script setup lang="ts">
// One task: what it is about, its subtasks, its links both ways, the runs that touched it, and all
// that its owner may change of it. Personal's is read-only in a tenant.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, get, inLevel } from '../../api'
import { notAdded, useChanges } from '../../changes'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import TextForm from '../../components/TextForm.vue'
import TimeOf from '../../components/TimeOf.vue'
import TimedWords from '../../components/TimedWords.vue'
import TypedForGone from '../../components/TypedForGone.vue'
import { near } from '../../days'
import { focusIfLost } from '../../focus'
import GraphCard from '../../graph/GraphCard.vue'
import { labelOf, pageIn } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { midnight, timed } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import LinksCard from '../artifacts/LinksCard.vue'
import NameForm from '../artifacts/NameForm.vue'
import TagsRow from '../artifacts/TagsRow.vue'
import TouchedBy from '../artifacts/TouchedBy.vue'
import PinButton from '../artifacts/PinButton.vue'
import { useVisit } from '../artifacts/visit'
import { useWords } from '../artifacts/words'
import UnsortedLine from '../inbox/UnsortedLine.vue'
import { InitiativeField } from '../initiatives/load'
import DuePill from './DuePill.vue'
import SubtasksCard from './SubtasksCard.vue'
import { type Added, fixedAt, isClosed, isPersonals, kindOf, saidOfAdded, saidOfStatus, saidOfUpdate, type Status, type StatusSet, type Sub, titleOf, type Typed, type Updated, type Whole } from './tasks'
import TaskPill from './TaskPill.vue'
import TaskSide from './TaskSide.vue'

const props = defineProps<{ level: string; id: string }>()
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Whole | null>(null)
useKept('task', found)
const today = ref(midnight())
const { failure, now } = usePoll<Whole>({
  ask: (signal) => get(inLevel(props.level, 'tasks', props.id), {}, signal),
  got: (answer) => {
    today.value = midnight()
    found.value = answer
  },
  every: () => 10_000,
  own: 'failure',
})
const GONE = ['TASK_NOT_FOUND', 'NOT_A_TASK']
const gone = computed(() => (GONE.includes(failure.value?.code ?? '') ? failure.value : null))
const task = computed(() => (gone.value ? null : found.value))
const title = computed(() => (task.value ? titleOf(task.value) : ''))
useTitle(() => title.value || undefined)
const visit = useVisit(props.level, () => task.value?.id)
const words = useWords(props.level)

const personal = computed(() => !!task.value && isPersonals(task.value))
const bare = computed(() => task.value?.id.replace(/^personal:/, '') ?? '')
/** Why nothing of it can be changed here. */
const fixed = computed(() => (task.value ? fixedAt(props.level, task.value) : null))

const changes = useChanges(() => props.level, now)
const { change, changeOf, inTurn, making } = changes
const statusOf = (id: string, to: Status) => [['tasks', 'status'], { status: to, tasks: [id] }, (answer: StatusSet) => saidOfStatus(answer, today.value)] as const
const set = (to: Status) => change(...statusOf(task.value?.id ?? '', to))
const toggle = (sub: Sub) => changeOf(sub.id, ...statusOf(sub.id, isClosed(sub) ? 'open' : 'done'))
const over = computed(() => !!task.value && isClosed(task.value))
const finish = () => set(over.value ? 'open' : 'done')
/** What was typed waits its turn, and says itself why it was refused; of two presses, the second
 * does nothing. */
const update = (asked: Record<string, string>, refused?: (failure: Failure) => void, began?: string) =>
  (refused ? inTurn<Updated> : change<Updated>)(
    ['tasks', task.value?.id ?? props.id, 'update'], asked, (answer) => saidOfUpdate(asked, answer, today.value, began), refused,
  )
const addSubtask = (typed: Typed) =>
  inTurn<Added>(['tasks', 'add'], { ...typed, parent: task.value?.id }, (answer) => saidOfAdded(answer, today.value), notAdded(typed.line))

const renaming = ref(false)
const writing = ref(false)
const adding = ref(false)
const writeButton = useTemplateRef('writeButton')
const buttons = { rename: useTemplateRef('renameButton'), add: useTemplateRef('addButton') }
/** A form that is done gives the focus back to what opened it. */
async function close(which: keyof typeof buttons): Promise<void> {
  if (which === 'rename') renaming.value = false
  else adding.value = false
  await nextTick()
  buttons[which].value?.focus()
}
const rename = async (to: string, began: string, refused: (why: Failure) => void) => to === title.value
  || await inTurn<Updated>(['tasks', task.value?.id ?? props.id, 'update'], { title: to }, (answer) => saidOfUpdate({ title: to }, answer, today.value, began), refused)
/** Where its description is typed; personal's in Personal alone. */
const describing = (of: string) => (props.level !== 'personal' && of.startsWith('personal:')
  ? null : { level: props.level, save: 'work.update', of, name: `the description of ${found.value ? titleOf(found.value) : 'this task'}` })
const place = computed(() => (task.value ? describing(task.value.id) : null))
async function copyLink(): Promise<void> {
  const address = window.location.origin + pageIn(props.level, 'tasks', task.value?.id ?? props.id)
  if (await attempt(() => navigator.clipboard.writeText(address))) tell('Copied the link to it.')
}
const facts = computed(() => {
  const of = task.value
  if (!of) return []
  return ([
    ['Level', personal.value ? 'Personal' : labelOf(props.level)],
    ['Made', timed(of.created_at)], ['Changed', timed(of.updated_at)], ['Id', of.id],
  ] as const).map(([fact, value]) => [fact, visible(value)] as const)
})
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'tasks')">Tasks</RouterLink><span>›</span>
      <template v-if="task?.part_of"><RouterLink :to="pageIn(level, 'tasks', task.part_of.id)">{{ titleOf(task.part_of) }}</RouterLink><span>›</span></template>
      <span>{{ title || visible(id) }}</span>
    </div>
    <EmptyState v-if="gone" title="This task is not here any more">
      <span>{{ gone.code === 'NOT_A_TASK' ? 'What has this id is no task.' : 'Its making was undone, or it is of another level.' }} <SaidWords :text="gone.hint ?? ''" /></span>
      <span class="row">
        <TypedForGone :place="describing(id)" />
        <RouterLink class="button" :to="pageIn(level, 'tasks')">See the tasks of {{ name }}</RouterLink>
        <RouterLink v-if="gone.code === 'NOT_A_TASK'" class="button" :to="pageIn(level, 'artifacts', id)">See what it is</RouterLink>
      </span>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="task">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Its status, dates and links change in Personal, and show here as they are there.</span>
        <RouterLink class="button" :to="pageIn('personal', 'tasks', bare)">Open in Personal</RouterLink>
      </div>
      <div v-else-if="fixed && task.read_only" class="personal-note">{{ fixed }}</div>
      <div v-if="task.archived" class="personal-note">
        <span class="grow"><b>It is archived.</b> It shows in no list and takes no change until it is active again.</span>
        <RouterLink class="button" :to="pageIn(level, 'artifacts', task.id)">Open it in Artifacts</RouterLink>
      </div>
      <div v-if="task.next" class="done-note">
        <span class="grow">
          <b><template v-if="task.status === 'done'">Done <TimeOf :at="task.closed_at" />.</template><template v-else>It was done once.</template></b> It repeats{{ task.repeats ? ` ${task.repeats}` : '' }}, so the next one is made already{{ task.next.due ? `: due ${near(task.next.due, today)}` : '' }}.
        </span>
        <RouterLink class="button" :to="pageIn(level, 'tasks', task.next.id)">Open the next one</RouterLink>
      </div>
      <div class="row">
        <div class="row grow">
          <LevelDot :personal="personal || level === 'personal'" said />
          <NameForm v-if="renaming" :level="level" form="work.update" types-on :of="task.id" :called="`another title for “${visible(title)}”`" label="Title" does="Rename" :begin="title" :save="rename" @cancel="close('rename')" />
          <h1 v-else>{{ title }}</h1>
          <span class="pill is-quiet">{{ task.part_of ? 'subtask' : 'task' }}</span>
          <TaskPill :status="task.status" />
          <DuePill v-if="['late', 'chase'].includes(kindOf(task, today))" :task="task" :today="today" />
        </div>
        <KeyButton act="finish" look="main" :unavailable="fixed ?? making" @press="finish">{{ over ? 'Open it again' : 'Mark done' }}</KeyButton>
        <KeyButton v-if="!renaming" ref="renameButton" act="rename" :unavailable="fixed" @press="renaming = true">Rename</KeyButton>
        <KeyButton v-if="!adding" ref="addButton" act="addLink" :unavailable="fixed" @press="adding = true">Add link</KeyButton>
        <PinButton :level="level" :of="{ id: task.id, name: title }" :visit="visit" />
        <KeyButton act="copyLink" @press="copyLink">Copy link</KeyButton>
      </div>
      <UnsortedLine v-if="task.unsorted" :level="level" :of="{ id: task.id, name: title }" :fixed="fixed" :change="change" />
      <div class="cards">
        <div class="stack double-card">
          <section class="card" aria-label="Description">
            <div class="row">
              <h2 class="grow">Description</h2>
              <KeyButton v-if="!writing" ref="writeButton" act="edit" small :unavailable="fixed" @press="writing = true">Edit</KeyButton>
            </div>
            <p v-if="task.status === 'waiting' && task.waiting_for" class="waits-note"><b>Waiting for</b> {{ visible(task.waiting_for) }}</p>
            <TextForm
              v-model:open="writing" :place="place" param="description" :now="task.description" :at="['tasks', task.id, 'update']" :said="() => 'Saved the description (work.update).'"
              :then="now" label="Description" opens="Edit" :maxlength="100_000" :fixed="fixed" @closed="focusIfLost(writeButton)"
            />
            <template v-if="!writing">
              <p v-if="task.description" class="described">{{ visible(task.description) }}</p>
              <p v-else class="muted">{{ fixed ? 'Nothing is written about it.' : 'Nothing written yet. A line on when it is done saves you working it out again.' }}</p>
            </template>
          </section>
          <SubtasksCard :level="level" :task="task" :today="today" :fixed="fixed" :toggle="toggle" :add="addSubtask" />
          <LinksCard
            :adding="adding" :level="level" :artifact="{ id: task.id, name: title }" :links="task.links" :types="words.links" :fixed="fixed" :changes="changes"
            @update:adding="$event ? (adding = true) : close('add')"
          />
          <GraphCard :id="task.id" :level="level" :name="title" :links="task.links" />
          <TouchedBy :id="task.id" :level="level" :name="task.title" />
        </div>
        <div class="stack">
          <TaskSide :task="task" :today="today" :fixed="fixed" :making="making" :set="set" :update="update">
            <InitiativeField :id="task.id" :level="level" :page="task" :fixed="fixed" :making="making" :changes="changes" />
          </TaskSide>
          <section class="card" aria-label="Details">
            <h2>Details</h2>
            <dl>
              <template v-if="task.previous">
                <dt>The one before</dt>
                <dd><RouterLink :to="pageIn(level, 'tasks', task.previous.id)">{{ task.previous.due ? `due ${near(task.previous.due, today)}` : titleOf(task.previous) }}</RouterLink></dd>
              </template>
              <template v-for="[fact, value] in facts" :key="fact"><dt>{{ fact }}</dt><dd :class="{ mono: fact === 'Id' }"><TimedWords :text="value" /></dd></template>
            </dl>
            <TagsRow :id="task.id" :level="level" :tags="task.tags" :fixed="fixed" :changes="changes" />
            <RouterLink v-if="!fixed" class="small" :to="pageIn(level, 'artifacts', task.id)">Archive it, in Artifacts</RouterLink>
          </section>
        </div>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the task…</p>
  </section>
</template>
