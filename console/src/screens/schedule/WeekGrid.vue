<script setup lang="ts">
// A week by its hours: each entry where it is on, whole days and the tasks that are due above them. An
// entry is moved with the mouse, or with the keys: Space picks it up, the arrows move it, Space sets it
// down and Esc puts it back. Nothing changes until it is set down, and then it stays where it was put
// while that is being done. Every time is the server's: what is drawn here counts with no time zone.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, useTemplateRef, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { daysTo, plus, shortDay, weekday, WEEKDAYS } from '../../days'
import { useKey, usePartKeys } from '../../keys'
import { NAMES_NOTHING, tell } from '../../notices'
import { goOn, inRow, toRow } from '../../rows'
import { visible } from '../../text'
import { isPersonals, type Task, titleOf } from '../tasks/tasks'
import { sentence } from './changes'
import EntryLink from './EntryLink.vue'
import { barsOf, DAY, dueOn, hoursOf, hoursShown, keyOf, lengthOf, minutesOf, type Part, partsOf, type Place, saidOf, STEP, timeOf, weekOf } from './schedule'
import type { ClockChange, Entry, RowKeys } from './shapes'
import TaskLink from './TaskLink.vue'

const props = defineProps<{
  level: string
  /** The Monday it begins with. */
  from: string
  entries: Entry[]; tasks: Task[]; changes: ClockChange[]
  today: string
  /** The time now, in minutes. */
  now: number
  /** Why nothing in this level can be changed. */
  stopped: string | null
  fixed: (one: Entry) => string | null
  /** Change it, once its reader said which ones it is about: whether that was done. */
  move: (one: Entry, to: Place) => Promise<boolean>
}>()
const emit = defineEmits<{ open: [one: Entry]; add: [day: string, at: string]; join: [one: Entry]; notes: [one: Entry]; keys: [now: RowKeys] }>()
const HOUR = 50 // px
const BAR = 25 // px, of a line of whole days
const box = useTemplateRef('box')
const how = useId()
const days = computed(() => weekOf(props.from))

// -- one that is picked up

interface Held extends Place { key: string; drag: boolean; /** Where in it the mouse has it: minutes, or days. */ grab: number }
const held = shallowRef<Held | null>(null)
/** Set down, and not answered yet. */
const moved = shallowRef(new Map<string, Place>())
const byKeys = computed(() => (held.value?.drag ? null : held.value))
const byKey = (key: string | undefined) => props.entries.find((one) => keyOf(one) === key)

/** `one` as it is where it was put: until the server says when it ends, that is by its length alone. */
function at(one: Entry, to: Place): Entry {
  if (one.all_day || to.at === null) return { ...one, day: to.day, last_day: plus(to.day, daysTo(one.day, one.last_day)) }
  if (to.day === one.day && to.at === one.at && to.minutes === one.minutes) return one
  const ends = minutesOf(to.at) + (to.minutes ?? 0)
  const last = Math.max(0, Math.ceil(ends / DAY) - 1)
  return { ...one, day: to.day, at: to.at, minutes: to.minutes, last_day: plus(to.day, last), until: one.until === null ? null : timeOf(ends % DAY) }
}
const placeOf = (one: Entry): Place => ({ day: one.day, at: one.at, minutes: one.minutes })
const shown = computed(() => props.entries.map((one) => {
  const to = byKeys.value?.key === keyOf(one) ? byKeys.value : moved.value.get(keyOf(one))
  return to ? at(one, to) : one
}))

function pickUp(one: Entry, drag: boolean, grab = 0): void {
  const why = props.fixed(one)
  if (why) tell(`${why}.`, { on: NAMES_NOTHING })
  else held.value = { key: keyOf(one), ...placeOf(byShown(one) ?? one), drag, grab }
}
const byShown = (one: Entry) => shown.value.find((other) => keyOf(other) === keyOf(one))
const putBack = () => { held.value = null }
async function setDown(): Promise<void> {
  const [one, to] = [byKey(held.value?.key), held.value]
  held.value = null
  if (!one || !to) return
  const before = moved.value.get(to.key) ?? placeOf(one)
  if (to.day === before.day && to.at === before.at && to.minutes === before.minutes) return
  const mine: Place = { day: to.day, at: to.at, minutes: to.minutes }
  moved.value = new Map(moved.value).set(to.key, mine)
  if (await props.move(one, mine).catch(() => false)) void follow(one, mine)
  if (moved.value.get(to.key) !== mine) return // it was moved on meanwhile
  const rest = new Map(moved.value)
  rest.delete(to.key)
  moved.value = rest
}
/** A series that goes on from another day of the week is known by that one: its reader stays at it. */
async function follow({ id }: Entry, { day, at }: Place): Promise<void> {
  await nextTick()
  const one = props.entries.find((other) => other.id === id && other.day === day && other.at === at)
  if (one) goOn(box.value?.querySelector<HTMLElement>(`[data-row="${CSS.escape(keyOf(one))}"] a`))
}

const STEPS: Record<string, [across: number, down: number]> = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }
function pressed(event: KeyboardEvent, key: string, one: Entry | null): void {
  if (event.altKey || event.ctrlKey || event.metaKey) return
  const mine = byKeys.value?.key === key ? byKeys.value : null
  const step = STEPS[event.key]
  if (event.shiftKey && !(mine && step?.[1])) return
  if (!step && event.key !== ' ' && !(mine && ['Enter', 'Escape', 'Tab'].includes(event.key))) return
  const to = step && !mine ? nextFrom(key, step) : undefined
  if (event.key === 'ArrowUp' && !mine && !to) return // out of the week (`rows.ts`)
  event.preventDefault()
  event.stopPropagation()
  if (step) return mine ? carry(mine, step, event.shiftKey) : void (to && toRow(box.value, to))
  if (!one) return tell('A task is due that day. Its due date is changed on its own page: Enter opens it.')
  if (event.repeat) return
  if (!mine) pickUp(one, false)
  else if (event.key === 'Escape') putBack()
  else if (event.key !== 'Tab') void setDown() // Tab leaves none in the air
}
function carry(mine: Held, [across, down]: [number, number], length: boolean): void {
  const at = mine.at === null ? null : minutesOf(mine.at)
  if (across) held.value = { ...mine, day: plus(mine.day, across) }
  else if (at === null) return
  else if (length) held.value = mine.minutes ? { ...mine, minutes: Math.max(STEP, mine.minutes + down * STEP) } : mine
  else {
    const to = at + down * STEP
    if (to >= 0 && to < DAY) held.value = { ...mine, at: timeOf(to) }
  }
}
/** What shows on each day, in the order the arrows walk it: whole days, tasks, then by the hour. */
const columns = computed(() => days.value.map((day, at) => [
  ...bars.value.filter((bar) => bar.first === at).map((bar) => keyOf(bar.one)),
  ...duesOf(day).map((task) => task.id),
  ...(parts.value[at] ?? []).filter((part) => !isAgain(part)).map((part) => keyOf(part.one)),
]))
function nextFrom(key: string, [across, down]: [number, number]): string | undefined {
  const from = columns.value.findIndex((column) => column.includes(key))
  const row = columns.value[from]?.indexOf(key) ?? 0
  if (down) return columns.value[from]?.[row + down]
  let to = from + across
  while (columns.value[to]?.length === 0) to += across // a day with nothing on is passed over
  const column = columns.value[to]
  return column?.[Math.min(row, column.length - 1)]
}
usePartKeys({
  name: 'In the week', at: () => (props.entries.length || props.tasks.length ? box.value : null), later: 'Tab goes to an entry. F1 there shows the keys that move it.',
  lines: () => {
    const now = byKeys.value
    if (!now) return [['Walk the entries', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], ...(props.stopped ? [] : [['Pick an entry up', 'Space'] as const]), ['Open it', 'Enter'], ['Open it in a tab', 'Ctrl+Enter'], ['Open it beside', 'Alt+Enter']]
    const [hour, length] = [now.at !== null, !!now.minutes]
    return [
      ['Move it a day', 'ArrowLeft | ArrowRight'], ...(hour ? [['Move it 15 minutes', 'ArrowUp | ArrowDown'] as const] : []),
      ...(length ? [['Make it shorter or longer', 'Shift+ArrowUp | Shift+ArrowDown'] as const] : []), ['Set it down', 'Space | Enter'],
    ]
  },
})
useKey(() => (byKeys.value ? 'cancel' : undefined), putBack, { does: () => 'Put it back where it was' }) // also when the focus went elsewhere
// each entry has these two; while none has the focus, they are the next one's (`NextLine.vue`)
const [joins, writes] = [inRow('join'), inRow('intoNotes')]
useKey(() => 'join', joins.press, { ...joins, spare: true })
useKey(() => 'intoNotes', writes.press, { ...writes, spare: true })
const tellKeys = () => emit('keys', { join: joins.enabled(), notes: writes.enabled() })
const tellSoon = () => { window.setTimeout(tellKeys) } // once the next one has the focus: `rows.ts` gives it back when the page changes between
watch(() => props.entries, tellKeys, { flush: 'post' }) // the one that had them may be gone
// a press of the mouse anywhere puts back one that the keys hold
const pointed = () => { if (byKeys.value) putBack() }
onMounted(() => { document.addEventListener('pointerdown', pointed) })
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', pointed)
  emit('keys', { join: false, notes: false })
})

// -- by the mouse

const parts = computed(() => days.value.map((day) => partsOf(shown.value, day)))
const hours = computed(() => hoursShown(parts.value.flat()))
const top = (minutes: number) => ((minutes - hours.value[0] * 60) / 60) * HOUR
const minuteAt = (event: MouseEvent) => {
  const { top: from } = (event.currentTarget as HTMLElement).getBoundingClientRect()
  return hours.value[0] * 60 + ((event.clientY - from) / HOUR) * 60
}
/** `days`: how many of them its bar shows, and `before` how many went before those. */
function start(event: DragEvent, one: Entry, days: number, before = 0): void {
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', titleOf(one))
  }
  const { top: from, left, width } = (event.currentTarget as HTMLElement).getBoundingClientRect()
  pickUp(one, true, one.at === null ? Math.max(0, before) + Math.floor(((event.clientX - left) / (width || 1)) * days) : ((event.clientY - from) / HOUR) * 60)
}
function over(event: DragEvent, day: string, whole: boolean): void {
  const now = held.value
  if (!now?.drag || (now.at === null) !== whole) return
  event.preventDefault()
  const to = whole
    ? { day: plus(day, -now.grab), at: null }
    : { day, at: timeOf(Math.min(DAY - STEP, Math.max(0, Math.round((minuteAt(event) - now.grab) / STEP) * STEP))) }
  if (to.day !== now.day || to.at !== now.at) held.value = { ...now, ...to }
}
function drop(event: DragEvent): void {
  if (!held.value?.drag) return
  event.preventDefault()
  void setDown()
}
/** Where the one that is dragged would be. */
const ghost = computed(() => {
  const one = held.value?.drag && byKey(held.value.key)
  return one && held.value && held.value.at !== null ? at(one, held.value) : null
})
const wholeGhost = computed(() => {
  const one = held.value?.drag && held.value.at === null && byKey(held.value.key)
  return one && held.value ? at(one, held.value) : null
})
const isOver = (day: string) => !!wholeGhost.value && wholeGhost.value.day <= day && day <= wholeGhost.value.last_day
function addAt(event: MouseEvent, day: string): void {
  if (props.stopped || held.value) return
  emit('add', day, timeOf(Math.min(DAY - 30, Math.floor(minuteAt(event) / 30) * 30)))
}

// -- what is drawn

const bars = computed(() => barsOf(shown.value.filter((one) => one.all_day), props.from))
const MOST = 4 // tasks of a day, until their reader asks for the others
const everyTask = ref(false)
const duesOf = (day: string) => {
  const dues = dueOn(props.tasks, day)
  return everyTask.value || dues.length <= MOST ? dues : dues.slice(0, MOST - 1)
}
const barRows = computed(() => Math.max(0, ...bars.value.map((bar) => bar.row + 1)))
/** A weekend with nothing on takes less room. */
const freeWeekend = computed(() => [5, 6].every((at) => !parts.value[at]?.length && !duesOf(days.value[at] ?? '').length && !bars.value.some((bar) => bar.last >= at)))
/** It goes on from a day that shows: that one is walked to, and moved. */
const isAgain = (part: Part) => part.more && part.one.day >= props.from
const changeOn = (day: string) => props.changes.find((change) => change.day === day)
/** The line above the week says which way the clocks go. */
const textOf = ({ turn, from, until }: ClockChange) => (turn === 'forward' ? `No ${from}–${until}` : `${from}–${until} comes twice`)
const isLow = (part: Part) => part.to - part.from < 42 // minutes: its title takes the line
const hasRoom = (part: Part) => part.to - part.from >= 65 && part.wide === part.columns // for its two buttons below the time
const LINE = 15 // px
/** How many lines of its title show, so that its time does too, and no line is cut in half. */
const linesOf = (part: Part) => Math.max(1, Math.floor((((part.to - part.from) / 60) * HOUR - 5) / LINE) - 1 - (hasRoom(part) ? 1 : 0) - (hasRoom(part) && part.one.notes.length ? 2 : 0))
const timesOf = ({ at: from, until }: Entry) => (until === null ? from : `${from}–${until === '00:00' ? '24:00' : until}`)
const styleOf = (part: Part) => ({
  top: `${top(part.from)}px`, height: `${((part.to - part.from) / 60) * HOUR - 1}px`, left: `calc(${(part.column * 100) / part.columns}% + 2px)`, width: `calc(${(part.wide * 100) / part.columns}% - 4px)`,
})
const NARROW = 64 // px: a column of a day with its hour and some words in it
/** The width of each day: more for one with much on at once, and less for a weekend with nothing on. */
const widths = computed(() => {
  const least = parts.value.map((on) => Math.max(0, ...on.map((part) => (part.columns > 1 ? Math.min(6, part.columns) * NARROW : 0))))
  return {
    '--days': least.map((px, at) => `minmax(${px}px, ${at > 4 && freeWeekend.value ? .5 : 1}fr)`).join(' '),
    minWidth: `${Math.max(620, 46 + least.reduce((all, px) => all + Math.max(75, px), 0))}px`,
  }
})
const said = (one: Entry) => saidOf(one, props.today, [...one.notes, props.fixed(one) && !isPersonals(one) ? 'can’t be moved here' : null, byKeys.value?.key === keyOf(one) ? 'picked up' : null])
const line = computed(() => {
  const one = byKeys.value && byKey(byKeys.value.key)
  const to = one && byKeys.value ? at(one, byKeys.value) : null
  if (!to) return ''
  // where the clocks change, the server alone says when it ends
  const isKnown = !props.changes.some(({ day }) => to.day <= day && day <= to.last_day)
  const when = to.at === null ? shortDay(to.day, props.today) : `${shortDay(to.day, props.today)} ${isKnown ? hoursOf(to, props.today) : to.at}`
  return `“${titleOf(to)}”, ${when}${to.minutes ? `, ${lengthOf(to.minutes)}` : ''}`
})
</script>

<template>
  <div ref="box" class="stack" tabindex="-1" role="group" aria-label="The week" data-rows="week" data-walks @focusin="tellKeys" @focusout="tellSoon">
    <div v-if="!stopped && entries.length" :id="how" class="row small muted timetable-how">
      <span>Drag an entry to move it. By keyboard:</span>
      <span class="row tight"><kbd>↑</kbd><kbd>↓</kbd><kbd>←</kbd><kbd>→</kbd> between entries</span>
      <span class="row tight"><kbd>Space</kbd> picks one up</span>
      <span class="row tight"><kbd>Enter</kbd> opens it</span>
    </div>
    <div class="card timetable">
      <div class="timetable-wide" :class="{ 'is-dragged-over': held?.drag }" :style="widths">
        <div class="timetable-heads">
          <span class="timetable-hours" />
          <div v-for="(day, col) in days" :key="day" class="timetable-head" :class="{ 'is-today': day === today, 'is-weekend': col > 4 }" :aria-current="day === today ? 'date' : undefined">
            <b>{{ WEEKDAYS[weekday(day)] }}</b> <span>{{ Number(day.slice(8)) }}</span><span v-if="day === today" class="timetable-today"> today</span>
          </div>
        </div>
        <div class="timetable-whole">
          <span class="timetable-hours small muted">all day</span>
          <div
            v-for="(day, col) in days" :key="day" class="timetable-cell" :class="{ 'is-weekend': col > 4, 'is-over': isOver(day) }" role="group" :aria-label="`${shortDay(day, today)}, all day`"
            :style="{ gridColumn: col + 2, paddingTop: `${barRows * BAR + 3}px` }" @dragover="over($event, day, true)" @drop="drop"
          >
            <TaskLink v-for="task in duesOf(day)" :key="task.id" :data-row="task.id" :level="level" :task="task" :today="today" @keydown="pressed($event, task.id, null)" />
            <KeyButton v-if="duesOf(day).length < dueOn(tasks, day).length" alike small look="link" @press="everyTask = true">and {{ dueOn(tasks, day).length - duesOf(day).length }} more</KeyButton>
          </div>
          <div v-for="bar in bars" :key="keyOf(bar.one)" class="entry-bar" :data-row="keyOf(bar.one)" :style="{ gridColumn: `${bar.first + 2} / ${bar.last + 3}`, marginTop: `${bar.row * BAR + 3}px` }">
            <EntryLink
              :level="level" :one="bar.one" :said="said(bar.one)" :how="stopped ? undefined : how" :held="byKeys?.key === keyOf(bar.one)" :gone="held?.drag && held.key === keyOf(bar.one)" :fixed="!!fixed(bar.one)"
              @open="emit('open', bar.one)" @keydown="pressed($event, keyOf(bar.one), bar.one)" @dragstart="start($event, bar.one, bar.last - bar.first + 1, daysTo(bar.one.day, from))" @dragend="putBack"
            >{{ bar.more ? '‹ ' : '' }}{{ titleOf(bar.one) }}{{ bar.goesOn ? `, until ${shortDay(bar.one.last_day, today)} ›` : '' }}</EntryLink>
          </div>
        </div>
        <div class="timetable-days" :style="{ height: `${(hours[1] - hours[0]) * HOUR}px` }">
          <div class="timetable-hours" aria-hidden="true"><span v-for="hour in hours[1] - hours[0]" :key="hour" class="small muted" :style="{ top: `${(hour - 1) * HOUR - (hour > 1 ? 8 : -2)}px` }">{{ timeOf((hours[0] + hour - 1) * 60) }}</span></div>
          <div
            v-for="(day, col) in days" :key="day" class="timetable-day" :class="{ 'is-today': day === today, 'is-weekend': col > 4 }" role="group" :aria-label="shortDay(day, today)"
            @click.self="addAt($event, day)" @dragover="over($event, day, false)" @drop="drop"
          >
            <div
              v-if="changeOn(day) && minutesOf(changeOn(day)!.from) >= hours[0] * 60" class="clock-change"
              :style="{ top: `${top(minutesOf(changeOn(day)!.from))}px`, height: `${((minutesOf(changeOn(day)!.until) - minutesOf(changeOn(day)!.from)) / 60) * HOUR}px` }"
            >{{ textOf(changeOn(day)!) }}</div>
            <div v-for="part in parts[col]" :key="keyOf(part.one)" class="entry-box" :class="{ 'is-low': isLow(part), 'has-room': hasRoom(part), 'is-thin': part.wide < part.columns }" :data-row="isAgain(part) ? undefined : keyOf(part.one)" :style="styleOf(part)">
              <EntryLink
                :level="level" :one="part.one" :said="said(part.one)" :how="stopped ? undefined : how" :held="byKeys?.key === keyOf(part.one)" :gone="held?.drag && held.key === keyOf(part.one)" :fixed="part.more || !!fixed(part.one)"
                :tabindex="isAgain(part) ? -1 : undefined"
                @open="emit('open', part.one)" @keydown="pressed($event, keyOf(part.one), part.one)" @dragstart="start($event, part.one, 1)" @dragend="putBack"
              >
                <span class="entry-title" :class="{ 'is-one': linesOf(part) === 1 }" :style="{ WebkitLineClamp: linesOf(part) }">{{ part.more ? '… ' : '' }}{{ isLow(part) ? `${part.one.at} ` : '' }}{{ titleOf(part.one) }}</span>
                <span v-if="!isLow(part)" class="entry-time">{{ part.more ? `until ${part.one.until}` : part.wide < part.columns ? part.one.at : timesOf(part.one) }}<template v-if="part.one.clock"> ({{ part.one.clock_at }} in {{ visible(part.one.clock) }})</template><template v-if="part.one.repeats"> ↻</template></span>
                <span v-for="note in hasRoom(part) ? part.one.notes : []" :key="note" class="entry-more">{{ sentence(visible(note)) }}</span>
              </EntryLink>
              <div v-if="!isAgain(part)" class="entry-acts">
                <KeyButton v-if="part.one.join" in-row="join" look="link" small :label="`Join: ${visible(part.one.join)}`" @press="emit('join', part.one)">Join</KeyButton>
                <KeyButton v-if="!isPersonals(part.one) || level === 'personal'" in-row="intoNotes" look="link" small :unavailable="part.one.document ? null : stopped" @press="emit('notes', part.one)">Notes</KeyButton>
              </div>
            </div>
            <div v-if="ghost?.day === day" class="entry-ghost" :style="{ top: `${top(minutesOf(ghost.at ?? ''))}px`, height: `${(Math.max(25, ghost.minutes ?? 0) / 60) * HOUR - 1}px` }"><b>{{ titleOf(ghost) }}</b><span>{{ ghost.at }}</span></div>
            <div v-if="day === today && now >= hours[0] * 60 && now <= hours[1] * 60" class="now-line" aria-hidden="true" :style="{ top: `${top(now)}px` }" />
          </div>
        </div>
      </div>
    </div>
    <div role="status">
      <div v-if="line" class="moving">
        <b>{{ line }}</b>
        <span v-if="byKeys?.at !== null" class="row tight"><kbd>↑</kbd><kbd>↓</kbd> 15 min</span>
        <span class="row tight"><kbd>←</kbd><kbd>→</kbd> a day</span>
        <span v-if="byKeys?.minutes" class="row tight"><kbd>Shift</kbd><kbd>↑</kbd><kbd>↓</kbd> its length</span>
        <span class="row tight"><kbd>Space</kbd> sets it down</span>
        <span class="row tight"><kbd>Esc</kbd> puts it back</span>
      </div>
    </div>
  </div>
</template>
