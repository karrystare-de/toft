<script setup lang="ts">
// A month by its weeks: what is on each day, four to a day, and what lasts several days, whole ones or
// not, as a bar over those.
// Nothing is moved here: the number of a day opens its week.
import { computed, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { monthDay, shortDay, WEEKDAYS } from '../../days'
import { usePartKeys } from '../../keys'
import { toRow } from '../../rows'
import type { Task } from '../tasks/tasks'
import { titleOf } from '../tasks/tasks'
import EntryLink from './EntryLink.vue'
import { type Bar, barsOf, dueOn, keyOf, saidOf, weekNumber, weekOf } from './schedule'
import type { Entry } from './shapes'
import TaskLink from './TaskLink.vue'

const props = defineProps<{
  level: string
  /** `2026-12`. */
  month: string
  /** Its weeks, each by its Monday. */
  weeks: string[]
  entries: Entry[]; tasks: Task[]; today: string
}>()
const emit = defineEmits<{ open: [one: Entry]; week: [day: string] }>()
const box = useTemplateRef('box')

const ROOM = 4 // on a day
const LINE = 24 // px, of a bar
type Thing = { id: string; one: Entry } | { id: string; task: Task }
const weeks = computed(() => props.weeks.map((from) => {
  // one of a single day stands among the others of that day
  const bars = barsOf(props.entries.filter((one) => one.day !== one.last_day), from)
  return {
    from, bars, lines: Math.max(0, ...bars.map((bar) => bar.row + 1)),
    days: weekOf(from).map((day) => {
      const on = props.entries.filter((one) => one.day === day && one.last_day === day).sort((a, b) => (a.at ?? '').localeCompare(b.at ?? ''))
      const all: Thing[] = [
        ...on.filter((one) => one.all_day).map((one) => ({ id: keyOf(one), one })),
        ...dueOn(props.tasks, day).map((task) => ({ id: task.id, task })),
        ...on.filter((one) => !one.all_day).map((one) => ({ id: keyOf(one), one })),
      ]
      const things = all.length > ROOM ? all.slice(0, ROOM - 1) : all
      return { day, things, more: all.length - things.length }
    }),
  }
}))
const barsOn = (bars: Bar[], at: number) => bars.filter((bar) => bar.first === at)
/** What shows on each day, a line of days for each week. */
const walked = computed(() => weeks.value.map(({ bars, days }) => days.map(({ things }, at) => [...barsOn(bars, at).map((bar) => keyOf(bar.one)), ...things.map((one) => one.id)])))

const STEPS: Record<string, [across: number, down: number]> = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }
function pressed(event: KeyboardEvent, key: string): void {
  const step = STEPS[event.key]
  if (!step || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  event.preventDefault()
  event.stopPropagation()
  const to = nextFrom(key, step)
  if (to) void toRow(box.value, to)
}
/** Down goes on in the same weekday of a later week, and across over the end of a week. */
function nextFrom(key: string, [across, down]: [number, number]): string | undefined {
  const all = walked.value.flat()
  const from = all.findIndex((day) => day.includes(key))
  const row = all[from]?.indexOf(key) ?? 0
  if (down && all[from]?.[row + down]) return all[from]?.[row + down]
  const by = across || down * 7
  let to = from + by
  while (all[to]?.length === 0) to += by // a day with nothing on is passed over
  return down > 0 ? all[to]?.[0] : down ? all[to]?.at(-1) : all[to]?.[Math.min(row, (all[to]?.length ?? 1) - 1)]
}
usePartKeys({
  name: 'In the month', at: () => (props.entries.length || props.tasks.length ? box.value : null), later: 'Tab goes to a day, and to what is on it.',
  lines: () => [['Walk the entries', 'ArrowUp | ArrowDown | ArrowLeft | ArrowRight'], ['Open it', 'Enter'], ['Open it in a tab', 'Ctrl+Enter'], ['Open it beside', 'Alt+Enter']],
})
const numberOf = (day: string) => (day.endsWith('-01') ? monthDay(day, day) : String(Number(day.slice(8))))
/** With the hour it begins at, and where it goes on from another week, the one it ends at. */
const textOf = ({ one, more, goesOn }: Bar) => `${more ? '‹ ' : ''}${one.at && !more ? `${one.at} ` : ''}${titleOf(one)}${goesOn ? ' ›' : more && one.until ? `, until ${one.until}` : ''}`
</script>

<template>
  <div ref="box" class="card month" tabindex="-1" role="group" aria-label="The month" data-rows="month" data-walks>
    <div class="month-wide">
      <div class="month-heads"><span class="small muted">wk</span><b v-for="name in WEEKDAYS" :key="name">{{ name }}</b></div>
      <div v-for="week in weeks" :key="week.from" class="month-week" role="group" :aria-label="`Week ${weekNumber(week.from)}`">
        <KeyButton class="month-number" alike small look="link" :label="`Open week ${weekNumber(week.from)}`" @press="emit('week', week.from)">{{ weekNumber(week.from) }}</KeyButton>
        <div
          v-for="({ day, things, more }, at) in week.days" :key="day" class="month-day" :class="{ 'is-other': !day.startsWith(month), 'is-weekend': at > 4, 'is-today': day === today }" role="group" :aria-label="shortDay(day, today)"
          :style="{ gridColumn: at + 2 }"
        >
          <KeyButton class="month-date" alike small look="link" :label="`Open the week of ${shortDay(day, today)}`" @press="emit('week', day)">{{ numberOf(day) }}</KeyButton>
          <span v-if="week.lines" class="month-bars-room" :style="{ height: `${week.lines * LINE}px` }" />
          <template v-for="thing in things" :key="thing.id">
            <TaskLink v-if="'task' in thing" :data-row="thing.id" :level="level" :task="thing.task" :today="today" @keydown="pressed($event, thing.id)" />
            <EntryLink v-else :data-row="thing.id" :level="level" :one="thing.one" :said="saidOf(thing.one, today, thing.one.notes)" fixed @open="emit('open', thing.one)" @keydown="pressed($event, thing.id)">{{ thing.one.at }} {{ titleOf(thing.one) }}</EntryLink>
          </template>
          <KeyButton v-if="more" alike small look="link" :label="`${more} more on ${shortDay(day, today)}: open its week`" @press="emit('week', day)">and {{ more }} more</KeyButton>
        </div>
        <div v-for="bar in week.bars" :key="keyOf(bar.one)" class="entry-bar in-month" :style="{ gridColumn: `${bar.first + 2} / ${bar.last + 3}`, marginTop: `${bar.row * LINE + 26}px` }">
          <EntryLink :data-row="keyOf(bar.one)" :level="level" :one="bar.one" :said="saidOf(bar.one, today, bar.one.notes)" fixed @open="emit('open', bar.one)" @keydown="pressed($event, keyOf(bar.one))">{{ textOf(bar) }}</EntryLink>
        </div>
      </div>
    </div>
  </div>
</template>
