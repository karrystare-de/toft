<script setup lang="ts">
// The tasks as cards, a column for each status. A card is moved with the mouse, or with the keys:
// Space picks it up, the arrows move it, Space sets it down and Esc puts it back. Nothing changes
// until it is set down, and then it stays where it was put while that is being done.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { useKey, usePartKeys } from '../../keys'
import { pageIn } from '../../levels'
import { NAMES_NOTHING, tell } from '../../notices'
import { toRow } from '../../rows'
import { number, visible } from '../../text'
import DuePill from './DuePill.vue'
import { dueWords, inInitiatives, inOrder, isClosed, isLately, isPersonals, lower, NAMES, partOf, type Status, STATUSES, type Task, titleOf } from './tasks'

const props = defineProps<{
  level: string; tasks: Task[]; today: string
  /** How many of each status there are, however long ago they were closed; null while a filter says
   * which show. */
  counts: Record<Status, number> | null
  /** The columns that show every task they have. */
  whole: Status[]
  /** Why nothing in this level can be changed. */
  stopped: string | null
  fixed: (task: Task) => string | null
  move: (task: Task, to: Status) => Promise<boolean>
  waitFor: (task: Task, whom: string) => Promise<boolean>
}>()
const emit = defineEmits<{ older: [status: Status] }>()
const box = useTemplateRef('box')
const cardsBox = useTemplateRef('cardsBox')
const how = useId()

interface Held { id: string; to: Status; drag: boolean }
const held = shallowRef<Held | null>(null)
/** Set down, and not answered yet. */
const moved = ref(new Map<string, { to: Status }>())
const last = ref<string | null>(null) // set down last: it shows, however many are before it
const asking = ref<string | null>(null) // set down on Waiting: for what?
const whom = ref('')

const byKeys = computed(() => (held.value?.drag ? null : held.value))
const where = (task: Task): Status =>
  (byKeys.value?.id === task.id ? byKeys.value.to : moved.value.get(task.id)?.to ?? task.status)

const MOST = 6 // cards in a column, until the reader asks for the others
const MATCHES = 50 // the same of what a filter left: more of those are looked for
const columns = computed(() => STATUSES.map((status) => {
  const all = props.tasks.filter((task) => where(task) === status).sort(inOrder)
  const shows = (task: Task, at: number) =>
    props.whole.includes(status) || [byKeys.value?.id, last.value].includes(task.id)
    || (!props.counts ? at < MATCHES : isClosed(task) ? isLately(task) : all.length <= MOST || at < MOST - 1)
  const cards = all.filter(shows)
  // one that is being moved is still counted where it was
  const other = props.counts ? all.length - props.tasks.filter((task) => task.status === status).length : 0
  const count = Math.max(all.length, (props.counts?.[status] ?? 0) + other)
  const closed = status === 'done' || status === 'dropped'
  const left = props.whole.includes(status) ? 0 : count - cards.length
  const which = !props.counts ? 'more' : closed ? 'from before' : 'more, due later'
  return { status, cards, count, left, more: `Show ${number(left)} ${which}` }
}))
const EMPTY: Record<Status, string> = {
  open: 'Nothing is open.',
  in_progress: 'Nothing is in progress. Move a card here when you start it.',
  waiting: 'Nothing is waiting.',
  done: 'Nothing done in the last 7 days.',
  dropped: 'Nothing dropped in the last 7 days.',
}
const byId = (id: string | undefined) => props.tasks.find((task) => task.id === id)

function pickUp(task: Task, drag: boolean): void {
  const why = props.fixed(task)
  if (why) tell(`${why}.`, { on: NAMES_NOTHING })
  else held.value = { id: task.id, to: where(task), drag }
}
function putBack(): void {
  held.value = null
}
async function setDown(to: Status): Promise<void> {
  const task = byId(held.value?.id)
  held.value = null
  if (!task || (moved.value.get(task.id)?.to ?? task.status) === to) return
  const mine = { to }
  moved.value.set(task.id, mine)
  last.value = task.id
  const done = await props.move(task, to)
  if (moved.value.get(task.id)?.to !== to) return // it was moved on meanwhile
  moved.value.delete(task.id)
  if (done && to === 'waiting' && !byId(task.id)?.waiting_for) await ask(task.id)
}
/** What a task waits for is asked once it is there, of a reader who is still at it. */
async function ask(id: string): Promise<void> {
  const at = document.activeElement
  const here = at === document.body || (at instanceof HTMLElement && at.dataset.row === id)
  keepTyped()
  whom.value = ''
  asking.value = id
  await nextTick()
  if (here) box.value?.querySelector<HTMLElement>('.ask input')?.focus()
}
/** What was typed for one is kept when another is asked about, or the page is left. */
function keepTyped(): void {
  const task = byId(asking.value ?? undefined)
  if (task && whom.value.trim()) void props.waitFor(task, whom.value.trim())
}
async function answer(keep: boolean): Promise<void> {
  const task = byId(asking.value ?? undefined)
  const text = whom.value.trim()
  if (task && keep && text && !await props.waitFor(task, text)) return // the notice says why; the text stays
  asking.value = null
  if (task) await toRow(box.value, task.id)
}

const STEPS: Record<string, [number, number]> = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }
function pressed(event: KeyboardEvent, task: Task): void {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const { key } = event
  const mine = byKeys.value?.id === task.id ? byKeys.value : null
  const step = STEPS[key]
  if (!step && key !== ' ' && !(mine && ['Enter', 'Escape', 'Tab'].includes(key))) return
  const to = step && !mine ? cardFrom(task, step) : undefined
  if (key === 'ArrowUp' && !mine && !to) return // out of the board (`rows.ts`)
  event.preventDefault()
  event.stopPropagation()
  if (step) return mine ? moveHeld(mine, step[0]) : void (to && toRow(box.value, to.id))
  if (event.repeat) return
  if (!mine) pickUp(task, false)
  else if (key === 'Escape') putBack()
  else if (key !== 'Tab') void setDown(mine.to) // Tab leaves no card in the air
}
function moveHeld(mine: Held, by: number): void {
  const to = STATUSES[STATUSES.indexOf(mine.to) + by]
  if (to) held.value = { ...mine, to }
}
function cardFrom(task: Task, [across, down]: [number, number]): Task | undefined {
  const cards = columns.value.map((column) => column.cards)
  const from = cards.findIndex((column) => column.includes(task))
  const row = cards[from]?.indexOf(task) ?? 0
  let to = cards[from]?.[row + down]
  if (across) {
    let at = from + across
    while (cards[at] && !cards[at]?.length) at += across // an empty column is passed over
    to = cards[at]?.[Math.min(row, (cards[at]?.length ?? 1) - 1)]
  }
  return to
}
usePartKeys({
  name: 'On the board', at: () => (props.stopped ? null : cardsBox.value), later: '↓ in the filter goes to the first card, or Tab to any. F1 there shows their keys.',
  lines: () => (byKeys.value
    ? [['Move it to another column', 'ArrowLeft | ArrowRight'], ['Set it down', 'Space | Enter']]
    : [['Walk the cards', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], ['Pick the card up', 'Space'], ['Open the task', 'Enter'], ['Open it in a tab', 'Ctrl+Enter'], ['Open it beside', 'Alt+Enter']]),
})
useKey(() => (byKeys.value ? 'cancel' : undefined), putBack, { does: () => 'Put the card back' }) // also when the focus went elsewhere
// a press of the mouse anywhere puts a card that the keys hold back
const pointed = () => { if (byKeys.value) putBack() }
onMounted(() => { document.addEventListener('pointerdown', pointed) })
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', pointed)
  keepTyped()
})

function start(event: DragEvent, task: Task): void {
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', titleOf(task))
  }
  pickUp(task, true)
}
function over(event: DragEvent, status: Status): void {
  if (!held.value?.drag) return
  event.preventDefault()
  if (held.value.to !== status) held.value = { ...held.value, to: status }
}
function drop(event: DragEvent, status: Status): void {
  if (!held.value?.drag) return
  event.preventDefault()
  void setDown(status)
}
const isTarget = (status: Status) =>
  held.value?.to === status && (byId(held.value.id)?.status !== status || !held.value.drag)

const said = (task: Task) => [
  titleOf(task), ...(task.unsorted ? ['unsorted'] : []), lower(where(task)), ...(isClosed(task) ? [] : [task.due ? dueWords(task, props.today) : 'no date']),
  ...(props.fixed(task) ? ['can’t be moved here'] : []), ...(byKeys.value?.id === task.id ? ['picked up'] : []),
].join(', ')
/** Closed, and staying so: its card says when, and no more. */
const ended = (task: Task) => isClosed(task) && byKeys.value?.id !== task.id
const line = computed(() => {
  const task = byId(byKeys.value?.id)
  return task && byKeys.value ? `Moving “${titleOf(task)}” from ${NAMES[task.status]} to ${NAMES[byKeys.value.to]}.` : ''
})
</script>

<template>
  <div ref="box" class="stack" tabindex="-1" role="group" aria-label="Board" data-rows="board" data-walks>
    <div v-if="!stopped" :id="how" class="row small muted">
      <span>Drag a card to change its status. By keyboard:</span>
      <span class="row tight"><kbd>↑</kbd><kbd>↓</kbd><kbd>←</kbd><kbd>→</kbd> between cards</span>
      <span class="row tight"><kbd>Space</kbd> picks one up</span>
      <span class="row tight"><kbd>Enter</kbd> opens it</span>
    </div>
    <div ref="cardsBox" class="board">
      <div
        v-for="column in columns" :key="column.status" class="column" :class="{ over: isTarget(column.status) }" role="group" :aria-label="NAMES[column.status]"
        @dragover="over($event, column.status)" @drop="drop($event, column.status)"
      >
        <div class="row tight"><b>{{ NAMES[column.status] }}</b><span class="muted small">{{ number(column.count) }}</span></div>
        <template v-for="task in column.cards" :key="task.id">
          <RouterLink
            class="task-card" :class="{ 'is-fixed': fixed(task), held: byKeys?.id === task.id, ended: ended(task) }" :to="pageIn(level, 'tasks', task.id)" :data-row="task.id"
            :aria-label="said(task)" :aria-describedby="stopped ? undefined : how" :draggable="!fixed(task)" @keydown="pressed($event, task)" @dragstart="start($event, task)" @dragend="putBack"
          >
            <span class="row tight top"><span class="grow strong">{{ titleOf(task) }}</span><span v-if="task.unsorted" class="pill is-quiet">unsorted</span></span>
            <span v-if="isPersonals(task)" class="row"><LevelDot personal /></span>
            <span v-if="ended(task)" class="muted small">{{ lower(task.status) }} <TimeOf :at="task.closed_at" /></span>
            <template v-else>
              <span v-if="task.waiting_for && where(task) === 'waiting'" class="waits small">for {{ visible(task.waiting_for) }}</span>
              <span v-if="task.due || task.priority !== 'normal' || task.repeats || task.subtasks" class="row tight small muted">
                <DuePill v-if="task.due" :task="task" :today="today" />
                <b v-if="task.priority === 'high'" class="high">high priority</b>
                <span v-else-if="task.priority === 'low'">low priority</span>
                <span v-if="task.repeats">↻ {{ task.repeats }}</span>
                <span v-if="task.subtasks">{{ number(task.subtasks_done) }} of {{ number(task.subtasks) }} subtasks</span>
              </span>
              <span v-if="task.part_of" class="muted small">{{ partOf(task) }}</span>
              <span v-if="task.initiative_ids.length" class="muted small">{{ inInitiatives(task) }}</span>
            </template>
          </RouterLink>
          <div v-if="asking === task.id && where(task) === 'waiting'" class="ask small">
            <label :for="`${how}-whom`">Waiting for what?</label>
            <input :id="`${how}-whom`" v-model="whom" class="line" type="text" maxlength="200" placeholder="who, since when" autocomplete="one-time-code" form="nowhere" @keydown.enter.stop.prevent="answer(true)" @keydown.esc.stop.prevent="answer(false)">
            <span><kbd>Enter</kbd> keeps it, <kbd>Esc</kbd> leaves it empty</span>
          </div>
        </template>
        <span v-if="!column.cards.length" class="muted small">{{ !counts ? 'None matches.' : column.count ? 'None in the last 7 days.' : EMPTY[column.status] }}</span>
        <div v-if="column.left > 0"><KeyButton alike small @press="emit('older', column.status)">{{ column.more }}<span class="hidden"> of {{ NAMES[column.status] }}</span></KeyButton></div>
      </div>
    </div>
    <div role="status">
      <div v-if="line" class="moving">
        <b>{{ line }}</b>
        <span class="row tight"><kbd>←</kbd><kbd>→</kbd> to another column</span>
        <span class="row tight"><kbd>Space</kbd> sets it down</span>
        <span class="row tight"><kbd>Esc</kbd> puts it back</span>
      </div>
    </div>
  </div>
</template>
