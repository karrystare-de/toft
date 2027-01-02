<script setup lang="ts">
// Screen 7: a week by its hours or a month by its days, of a level's entries and, read-only, of
// Personal's; the tasks that are due then; and beside a week that is not over, when there is time and
// what needs some. The server says every day and time, and what day it is: this page lays them out. A
// week that could not be read says so: it never looks like one with nothing on.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post } from '../../api'
import { useChanges } from '../../changes'
import DraftLine from '../../components/DraftLine.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import PageTitle from '../../components/PageTitle.vue'
import SaidWords from '../../components/SaidWords.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { monday, monthsOf, plus, shortDay } from '../../days'
import { useDraft } from '../../drafts'
import { useFilters } from '../../filters'
import { focusFrom } from '../../focus'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { filteredBy } from '../../looking'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { clockOf, midnight } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { isPersonals, type Task } from '../tasks/tasks'
import { joinAt, openNotes, saidOfChange, saidOfSeries, type Scope } from './changes'
import EntryBox from './EntryBox.vue'
import { type Fields, typedDay } from './fields'
import ImportBox from './ImportBox.vue'
import MonthGrid from './MonthGrid.vue'
import NextLine from './NextLine.vue'
import PlanCards from './PlanCards.vue'
import { DAY, fixedAt, keyOf, lengthOf, minutesOf, monthAfter, type Place, shownIn, spanOf, timeOf, weekNumber, weeksOf } from './schedule'
import SetAside from './SetAside.vue'
import type { Changed, ClockChange, Entry, Found, Reading, RowKeys, Slot, Whole } from './shapes'
import WeekGrid from './WeekGrid.vue'
import WhichOnes from './WhichOnes.vue'
import { askWhole } from './whole'

const props = defineProps<{ level: string; /** An entry that opens over its week. */ id?: string }>()
const router = useRouter()
const route = useRoute()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')
/** Why nothing in this level can be changed. */
const stopped = computed(() => notActive(props.level))

// -- which days

const { filters, pick } = useFilters(['when', 'show', 'personal'])
const today = ref(midnight())
const entrysDay = ref<string | null>(null) // of the entry that the address names, once it is known
const shown = computed(() => {
  if (props.id) return { day: entrysDay.value ?? today.value }
  return (filters.value.when ? shownIn(filters.value.when) : null) ?? (filters.value.show === 'month' ? { month: today.value.slice(0, 7) } : { day: today.value })
})
/** The address names no day: its reader sees this week, and hears why. */
const isNoDay = computed(() => !props.id && !!filters.value.when && !shownIn(filters.value.when))
const month = computed(() => ('month' in shown.value ? shown.value.month : null))
const weeks = computed(() => ('month' in shown.value ? weeksOf(shown.value.month) : [monday(shown.value.day)]))
const from = computed(() => weeks.value[0] ?? '')
const to = computed(() => plus(weeks.value.at(-1) ?? '', 6))
const isNow = computed(() => (month.value ? month.value === today.value.slice(0, 7) : from.value === monday(today.value)))

/** To the week of a day, or to a month; this week, and this month, name no day, so that the screen that
 * was left with one of them opens with the one of its day. */
async function goTo(when: string): Promise<void> {
  const isDay = when.length === 10
  const isThisOne = isDay ? monday(when) === monday(today.value) : when === today.value.slice(0, 7)
  const asked = { when: isThisOne ? '' : isDay ? monday(when) : when, show: isDay ? '' : 'month' }
  if (!props.id) await pick(asked)
  else await router.push(filteredBy(pageIn(props.level, 'schedule'), given(asked), {}))
}
const given = (some: Record<string, string>) => Object.fromEntries(Object.entries(some).filter(([, value]) => value))
const step = (by: number) => goTo(month.value ? monthAfter(month.value, by) : plus(from.value, by * 7))
/** The month that most of the week is in; and of a month, this week when it is in it, else its first. */
const showMonth = () => goTo(plus(from.value, 3).slice(0, 7))
const showWeek = () => goTo(month.value === today.value.slice(0, 7) ? today.value : `${month.value}-01`)
useKey(() => 'view', () => void (month.value ? showWeek() : showMonth()), { does: () => (month.value ? 'Show the week' : 'Show the month') })

const typedTo = ref('')
const notThere = shallowRef<Failure | Reading['wrong']>(null)
const dayBox = useTemplateRef('dayBox')
useKey(() => 'when', () => dayBox.value?.focus(), { does: () => 'Go to a day' })
/** The server reads the day, as it does in an entry's form: `28 mar`, `fri`. */
async function goToTyped(): Promise<void> {
  const text = typedTo.value.trim()
  if (!text) return
  notThere.value = null
  try {
    const said = await post<Reading>(inLevel(props.level, 'schedule', 'read'), { kind: 'deadline', day: text })
    if (text !== typedTo.value.trim()) return
    if (said.wrong) return void (notThere.value = said.wrong)
    typedTo.value = ''
    await goTo(month.value ? said.day.slice(0, 7) : said.day)
  } catch (error) {
    if (text === typedTo.value.trim()) notThere.value = failureOf(error)
  }
}

// -- what is on

const found = shallowRef<Found | null>(null)
useKept('schedule', found)
const isDayKnown = computed(() => !props.id || entrysDay.value !== null)
const { now: lookAtDays, failure } = usePoll<Found | null>({
  ask: async (signal) => (isDayKnown.value ? get<Found>(inLevel(props.level, 'schedule'), { when: `${from.value}..${to.value}` }, signal) : null),
  got: (answer) => {
    if (!answer) return
    today.value = answer.now.slice(0, 10)
    found.value = answer
  },
  every: () => 20_000,
  key: () => [isDayKnown.value, from.value, to.value].join(' '),
})
const here = computed(() => (found.value?.from === from.value && found.value.to === to.value ? found.value : null))
const day = shallowRef<Found | null>(null) // today's
const { now: lookAtToday } = usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'schedule'), { when: 'today' }, signal),
  got: (answer) => {
    today.value = answer.now.slice(0, 10)
    day.value = answer
  },
  every: () => 20_000,
})
const withPersonal = computed(() => filters.value.personal !== 'no')
const some = <One extends { id: string }>(all: readonly One[] | undefined) => (all ?? []).filter((one) => withPersonal.value || !isPersonals(one))
const entries = computed(() => some(here.value?.entries))
const tasks = computed(() => some<Task>(here.value?.tasks))
const minutesNow = computed(() => Number(here.value?.now.slice(11, 13) ?? 0) * 60 + Number(here.value?.now.slice(14, 16) ?? 0))

const taken = shallowRef<RowKeys>({ join: false, notes: false })
const plans = useTemplateRef('plans')
/** The weeks from this one to three on, where there is something to plan. */
const isPlanned = computed(() => !month.value && !stopped.value && isDayKnown.value && from.value >= monday(today.value) && from.value <= plus(monday(today.value), 21))
const look = async (): Promise<void> => { await Promise.all([lookAtDays(), lookAtToday(), plans.value?.now()]) }

const span = computed(() => (month.value ? `${monthsOf([`${month.value}-01`])} ${month.value.slice(0, 4)}` : spanOf(from.value)))
useTitle(() => (isNow.value ? 'Schedule' : `Schedule, ${span.value}`))
const turnOf = ({ day: on, turn }: ClockChange) => `the clocks go ${turn} on ${shortDay(on, today.value)}`
const besides = computed(() => [...(month.value ? [] : [`week ${weekNumber(from.value)}`]), ...(here.value?.clock_changes ?? []).map(turnOf)].join(' · '))

// -- to change it

const { change, inTurn } = useChanges(() => props.level, look)
const fixed = (one: Entry) => fixedAt(props.level, one)
const asking = shallowRef<{ title: string; only: string; repeats: string; answer: (which: Scope | null) => void } | null>(null)
/** Move or stretch one. Of a series, its reader says first which ones: that day alone, or every one. */
async function move(one: Entry, to: Place): Promise<boolean> {
  const { level } = props
  let scope: Scope | null = null
  if (one.series) {
    const words = to.day === one.day && to.at === one.at ? `Make it ${lengthOf(to.minutes ?? 0)} long` : `Move it to ${shortDay(to.day, today.value)}${to.at ? ` ${to.at}` : ''}`
    scope = await new Promise<Scope | null>((answer) => {
      asking.value = { title: `${words}?`, only: `Only ${shortDay(one.day, today.value)}`, repeats: saidOfSeries(one), answer }
    })
    asking.value = null
    if (!scope || level !== props.level) return false
  }
  // its turn may come after another move of it: what is new is new to what it is by then
  return inTurn<Changed>(['schedule', one.id, 'update'], async () => {
    const it = here.value?.entries.find((other) => keyOf(other) === keyOf(one)) ?? one
    const said = {
      ...(to.day === it.day ? {} : { day: to.day }), ...(to.at === null || to.at === it.at ? {} : { at: to.at }),
      ...(to.minutes === null || to.minutes === it.minutes ? {} : { length: lengthOf(to.minutes) }),
    }
    return { ...(Object.keys(said).length ? said : { day: to.day }), ...(scope && { on: it.on }), ...(scope === 'every' && { every: true }), seen: it.edit }
  }, saidOfChange)
}
const finding = shallowRef<Task | null>(null)
/** The next task has the focus once one has its hour; after the last one it would be the page's start. */
async function foundOne(): Promise<void> {
  finding.value = null
  await nextTick()
  focusFrom(addButton.value?.$el)
}
const importing = ref(false)

// -- one entry, or a new one

const editing = shallowRef<{ id?: string; on?: string | null; begins?: Partial<Fields>; timed?: boolean } | null>(null)
const draft = useDraft(() => ({ level: props.level, save: 'schedule.create', name: 'a new entry' }))
const addButton = useTemplateRef('addButton')
const openEntry = (one: Entry) => { editing.value = { id: one.id, on: one.series ? one.on : null } }
/** `timed`: its reader picked that time, and did not only ask for a new one. */
function add(day: string, at?: string, timed = false): void {
  editing.value = { begins: { day: typedDay(day), ...(at ? { at } : {}) }, timed }
}
/** Today from the next half hour on, or the first day of another week. */
function addHere(): void {
  if (!isNow.value && !month.value) return add(from.value)
  // Ctrl+K presses the button before the page heard what is on today: the computer has the same clock
  const minutes = minutesOf(day.value?.now.slice(11, 16) ?? clockOf(new Date()))
  add(today.value, minutes > minutesOf('09:00') ? timeOf(Math.min(DAY - 30, Math.ceil(minutes / 30) * 30)) : undefined)
}
const fill = ({ day: on, at, length }: Slot) => { editing.value = { begins: { kind: 'time_block', day: typedDay(on), at, length }, timed: true } }
async function close(): Promise<void> {
  editing.value = null
  if (!props.id) return
  await nextTick()
  const at = monday(entrysDay.value ?? today.value)
  await router.replace(filteredBy(pageIn(props.level, 'schedule'), at === monday(today.value) ? {} : { when: at }, {})) // the week that is under it
}
/** The entry that the address names: its week shows, and it opens. Of a series, the day that the address
 * names, or its next one. */
usePoll<Whole | null>({
  ask: async (signal) => (props.id ? askWhole(props.level, props.id, typeof route.query.on === 'string' ? route.query.on : null, signal) : null),
  got: (one) => {
    if (!one || editing.value) return
    entrysDay.value = one.on ? one.day : one.next?.day ?? one.day
    editing.value = { id: one.id, on: one.on ?? one.next?.on ?? null }
  },
  every: () => {
    // it can't be read: its form says why, over this week
    if (props.id && entrysDay.value === null) {
      editing.value ??= { id: props.id }
      entrysDay.value = today.value
    }
    return null
  },
  own: 'failure',
})
const notes = (one: { id: string; document: string | null; on: string | null; series: boolean }) =>
  openNotes(props.level, { id: one.id, document: one.document, on: one.series ? one.on : null }, router, look)
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle :of="route.params.id ? { level, page: 'schedule', title: 'Schedule' } : undefined">Schedule</PageTitle>
        <NextLine v-if="day" :level="level" :entries="some(day.entries)" :now="day.now" :stopped="stopped" :taken="taken" @open="openEntry" @join="joinAt($event.join)" @notes="notes" />
        <div v-else class="muted">Asking for today…</div>
      </div>
      <KeyButton act="importFile" :unavailable="stopped" @press="importing = true">Import .ics…</KeyButton>
      <KeyButton ref="addButton" act="add" look="main" :unavailable="stopped" @press="addHere">New entry…</KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <DraftLine v-if="!editing" :draft="draft" opens="New entry" :fixed="stopped" @gone="addButton?.focus()" />
    <PlanCards v-if="isPlanned" ref="plans" :level="level" :from="from" :to="to" :today="today" :whose="inTenant ? `${name}’s and Personal’s` : 'your'" @slot="fill" @find="finding = $event" />
    <SetAside v-if="finding" :key="finding.id" :level="level" :task="finding" :today="today" :change="change" @done="foundOne" />

    <div class="row">
      <div class="row tight">
        <KeyButton act="previous" :label="month ? 'The month before' : 'The week before'" look="icon" @press="step(-1)"><ShapeIcon shape="back" /></KeyButton>
        <KeyButton act="today" :current="isNow" @press="goTo(month ? today.slice(0, 7) : today)">{{ month ? 'This month' : 'This week' }}</KeyButton>
        <KeyButton act="next" :label="month ? 'The month after' : 'The week after'" look="icon" @press="step(1)"><ShapeIcon shape="forward" /></KeyButton>
      </div>
      <h2 class="grow" role="status">{{ span }} <span class="muted small">{{ besides }}</span></h2>
      <label class="field go-to-day" :class="{ wrong: notThere }">
        <input ref="dayBox" v-model="typedTo" type="text" maxlength="40" aria-label="Go to a day" placeholder="Go to 28 Mar" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!notThere" @input="notThere = null" @keydown.enter.prevent="goToTyped" @keydown.esc="typedTo = ''">
        <KeyHint act="when" />
      </label>
      <div class="segments" role="group" aria-label="Show">
        <KeyButton alike look="segment" :current="!month" @press="month && showWeek()">Week</KeyButton>
        <KeyButton alike look="segment" :current="!!month" @press="month || showMonth()">Month</KeyButton>
      </div>
      <KeyHint act="view" />
    </div>
    <div v-if="notThere" class="problem" role="alert"><SaidWords :text="[notThere.message, notThere.hint].filter(Boolean).join('. ')" /></div>
    <div v-if="isNoDay" class="problem" role="alert">The address names no day and no month: “{{ visible(filters.when) }}”. This is the current week.</div>

    <div class="row small timetable-legend">
      <span class="row tight"><span class="kind-dot is-meeting" />meeting</span>
      <span class="row tight"><span class="kind-dot is-time_block" />time block</span>
      <span class="row tight"><span class="kind-dot is-deadline" />deadline</span>
      <span class="row tight"><span class="kind-dot is-task" />a task’s due date</span>
      <label v-if="inTenant" class="check"><input type="checkbox" :checked="withPersonal" @change="pick({ personal: withPersonal ? 'no' : '' })"><span class="kind-dot is-personals" /><ShapeIcon shape="lock" />Personal’s, read-only</label>
    </div>
    <template v-if="here">
      <EmptyState v-if="!entries.length && !tasks.length" :title="here.entries.length || here.tasks.length ? `Nothing of ${name}’s own in this ${month ? 'month' : 'week'}` : `Nothing in this ${month ? 'month' : 'week'} yet`">
        <span v-if="!stopped">Add an entry, or bring some in from an <code>.ics</code> file.</span>
      </EmptyState>
      <MonthGrid v-if="month" :level="level" :month="month" :weeks="weeks" :entries="entries" :tasks="tasks" :today="today" @open="openEntry" @week="goTo" />
      <WeekGrid
        v-else :key="from" :level="level" :from="from" :entries="entries" :tasks="tasks" :changes="here.clock_changes" :today="today" :now="minutesNow" :stopped="stopped" :fixed="fixed" :move="move"
        @open="openEntry" @add="(on, at) => add(on, at, true)" @join="joinAt($event.join)" @notes="notes" @keys="taken = $event"
      />
    </template>
    <div v-else class="card timetable-wait muted" role="status">{{ failure ? `The ${month ? 'month' : 'week'} could not be read, so nothing here says what is on in it.` : `Asking for ${span}…` }}</div>
    <p class="muted small">
      {{ month ? 'Pick a day’s number to open its week. ' : '' }}{{ here ? `Times are by this computer’s clock (${here.zone}). ` : '' }}The schedule shows what you put in it. It runs nothing and sends no reminder; reading it records no run.
    </p>

    <WhichOnes v-if="asking" :title="asking.title" :only="asking.only" keep="Put it back" over @keep="asking.answer(null)" @pick="asking.answer($event)">{{ asking.repeats }}</WhichOnes>
    <EntryBox
      v-if="editing" :id="editing.id" :key="`${editing.id} ${editing.on}`" :level="level" :today="today" :on="editing.on" :begins="editing.begins" :timed="editing.timed" :change="change" :then="look"
      @done="close" @join="joinAt" @notes="notes"
    />
    <ImportBox v-if="importing" :level="level" :then="look" @done="importing = false" />
  </section>
</template>
