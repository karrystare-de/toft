<script setup lang="ts">
// One week over all levels, or a day of it as a list. The tenants' part is times and lengths; Personal's
// is asked of Personal, as its own schedule has it. The server says every day and time. What could not
// be read is said: an hour that looks free may not be.
import { computed, nextTick, shallowRef, useTemplateRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { monday, plus, shortDay, weekOf } from '../../days'
import { focusFrom, focusIfLost } from '../../focus'
import { start } from '../../levels'
import { usePoll } from '../../poll'
import { minutesOf, several, shownIn, spanOf } from '../schedule/schedule'
import type { Entry } from '../schedule/shapes'
import { visible } from '../../text'
import { midnight } from '../../time'
import { useKept } from '../../visits'
import DayList from './DayList.vue'
import { ofGlobal } from './numbers'
import type { MyFree, Week } from './shapes'
import { entryOf, nameOf, overlapsOf, pairOf } from './week'
import WeekHours from './WeekHours.vue'

const props = defineProps<{ /** A day of the week that shows, and the day that shows as a list; '' for none. */ week: string; day: string }>()
const emit = defineEmits<{ go: [to: { week: string; day: string }] }>()
const EVERY = 60_000 // ms
const LISTED = 4 // overlaps, by name

// -- which days

/** A day as the address has it; null for what is none. */
function dayIn(text: string): string | null {
  const shown = shownIn(text)
  return shown && 'day' in shown ? shown.day : null
}
const tenants = shallowRef<Week | null>(null)
const mine = shallowRef<{ from: string; entries: Entry[] } | null>(null)
/** The tenant that the console is held to, which is refused what Personal has on: it isn't asked for. */
const heldTo = computed(() => { const to = start.value?.held_to; return to && to !== 'personal' ? to : null })
const today = computed(() => tenants.value?.now.slice(0, 10) ?? midnight())
const day = computed(() => dayIn(props.day))
const from = computed(() => monday(day.value ?? dayIn(props.week) ?? today.value))
const to = computed(() => plus(from.value, 6))
const isNow = computed(() => (day.value ?? from.value) === (day.value ? today.value : monday(today.value)))
const title = computed(() => {
  if (day.value) return `${shortDay(day.value, today.value)}${isNow.value ? ', today' : ''}`
  return `Week ${weekOf(from.value).week}, ${spanOf(from.value)}${isNow.value ? ', this week' : ''}`
})
/** This week is at the page's own address. */
const showWeek = (of: string) => emit('go', { day: '', week: monday(of) === monday(today.value) ? '' : monday(of) })
const showDay = (of: string) => emit('go', { day: of, week: '' })
const section = useTemplateRef('section')
// a day's name leads to its list, where the way back is; and that leads to the day's name
watch(() => props.day, async (now, before) => {
  const had = document.activeElement
  await nextTick()
  if (!had || had.isConnected) return
  const to = section.value?.querySelector<HTMLElement>(now ? '.every-back' : `[data-day="${before}"] button`)
  focusFrom(to) // the new address gave it to the page
  focusIfLost(to)
})
const step = (by: number) => (day.value ? showDay(plus(day.value, by)) : showWeek(plus(from.value, by * 7)))

// -- what is on

useKept('the week', tenants)
useKept('the week of Personal', mine)
const { failure: noTenants } = usePoll<Week>({
  ask: (signal) => get(ofGlobal('week'), { day: from.value }, signal),
  got: (answer) => { tenants.value = answer },
  every: () => EVERY,
  key: () => from.value,
})
const { failure: noMine } = usePoll<{ from: string; entries: Entry[] }>({
  ask: async (signal) => ({ from: from.value, ...(heldTo.value ? { entries: [] } : await get<{ entries: Entry[] }>(inLevel('personal', 'week'), { when: `${from.value}..${to.value}` }, signal)) }),
  got: (answer) => { mine.value = answer },
  every: () => (heldTo.value ? null : EVERY),
  key: () => from.value,
})
const free = shallowRef<{ day: string; told: MyFree } | null>(null)
usePoll<{ day: string; told: MyFree } | null>({
  ask: async (signal) => (day.value && !heldTo.value ? { day: day.value, told: await get<MyFree>(inLevel('personal', 'week', 'free'), { when: day.value }, signal) } : null),
  got: (answer) => { free.value = answer },
  every: () => (day.value && !heldTo.value ? EVERY : null),
  key: () => day.value,
})
const theirs = computed(() => (tenants.value?.from === from.value ? tenants.value : null))
const ours = computed(() => (mine.value?.from === from.value ? mine.value.entries : null))
/** Both have answered, or failed to: then what there is shows. */
const isTold = computed(() => !!(theirs.value ?? noTenants.value) && !!(ours.value ?? noMine.value) && !!(theirs.value ?? ours.value))
const entries = computed(() => [...ours.value ?? [], ...(theirs.value?.busy ?? []).map(entryOf)])
/** The levels whose entries are not all here. */
const missing = computed(() => [...new Set([
  ...(ours.value ? [] : [nameOf('personal')]), ...(theirs.value ? theirs.value.unread.map(({ level }) => nameOf(level)) : ['the tenants']),
])])
const overlaps = computed(() => overlapsOf(entries.value, from.value))
const now = computed(() => minutesOf(theirs.value?.now.slice(11, 16) ?? '00:00'))
</script>

<template>
  <section ref="section" class="group" aria-labelledby="every-schedule">
    <div class="row">
      <h2 id="every-schedule" class="grow">Global schedule <span class="muted small" role="status">{{ title }}</span></h2>
      <KeyButton v-if="day" act="view" class="every-back" @press="showWeek(day)">Show the week</KeyButton>
      <div class="row tight">
        <KeyButton act="previous" :label="day ? 'The day before' : 'The week before'" look="icon" @press="step(-1)"><ShapeIcon shape="back" /></KeyButton>
        <KeyButton act="today" :current="isNow" @press="day ? showDay(today) : showWeek(today)">{{ day ? 'Today' : 'This week' }}</KeyButton>
        <KeyButton act="next" :label="day ? 'The day after' : 'The week after'" look="icon" @press="step(1)"><ShapeIcon shape="forward" /></KeyButton>
      </div>
    </div>
    <template v-if="isTold">
      <div v-if="heldTo" class="card muted small" role="status">Personal’s entries are not here, so an hour that looks free may not be: TOFT_TENANT holds this console to {{ visible(heldTo) }}.</div>
      <div v-if="missing.length" class="problem" role="status">Not every entry of {{ several(missing) }} is here, so an hour that looks free may not be.</div>
      <DayList v-if="day" :day="day" :entries="entries" :overlaps="overlaps" :today="today" :free="free?.day === day && theirs && !missing.length ? free.told : null" />
      <template v-else>
        <div class="row small every-overlaps">
          <span v-if="!overlaps.length" class="muted">No overlaps {{ missing.length || heldTo ? 'among what is here' : isNow ? 'this week' : 'in this week' }}.</span>
          <template v-else>
            <b>{{ overlaps.length }} {{ overlaps.length === 1 ? 'overlap' : 'overlaps' }}:</b>
            <KeyButton v-for="(two, at) in overlaps.slice(0, LISTED)" :key="at" alike small look="link" @press="showDay(two.day)">{{ shortDay(two.day, today) }} {{ two.at }} to {{ two.until }}, {{ pairOf(two) }}</KeyButton>
            <KeyButton v-for="next in overlaps.slice(LISTED, LISTED + 1)" :key="next.day" alike small look="link" @press="showDay(next.day)">and {{ overlaps.length - LISTED }} more</KeyButton>
          </template>
        </div>
        <WeekHours :from="from" :entries="entries" :today="today" :now="now" @day="showDay" />
      </template>
    </template>
    <div v-else class="card muted every-wait" role="status">{{ noTenants && noMine ? 'The week could not be read, so nothing here says what is on in it.' : `Asking every level for ${day ? shortDay(day, today) : spanOf(from)}…` }}</div>
    <p class="muted small">
      A tenant’s entry shows its time and length alone: open the tenant to see what it is. Personal’s show in full. An archived tenant is not in it.
      {{ day ? '' : `${isNow ? 'The red dot is now. ' : ''}Pick a day to read it as a list.` }}
    </p>
  </section>
</template>
