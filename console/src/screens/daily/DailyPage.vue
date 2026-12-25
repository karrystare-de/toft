<script setup lang="ts">
// Screen 11: the daily log. It opens at today's, and steps through the days that have one.
// Looking makes nothing: a day with no log says so, and today's is made when its reader asks.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { longDay, monthsOf, shortDay, stripDay } from '../../days'
import { followLost } from '../../focus'
import { notActive, pageIn } from '../../levels'
import { attempt, changed, tell } from '../../notices'
import { usePoll } from '../../poll'
import { useTitle } from '../../title'
import { NEW, stillSo, useDocumentChanges } from '../documents/changes'
import { madeNow } from '../documents/fresh'
import { flushed } from '../documents/keeper'
import TrashNote from '../documents/TrashNote.vue'
import DayLog from './DayLog.vue'
import type { Day, Started } from './shapes'

const props = defineProps<{ level: string; day?: string }>()
const router = useRouter()
/** The day that shows: the one of the address, or what was today as the page opened. Another day
 * that begins meanwhile takes no text from under its reader. */
const shown = ref(props.day ?? null)
const said = shallowRef<Day | null>(null)
const { failure, now } = usePoll<Day>({
  ask: (signal) => get(inLevel(props.level, 'daily', shown.value ?? 'today'), {}, signal),
  got(answer) {
    said.value = answer
    shown.value = answer.day
  },
  every: () => 10_000,
  own: 'failure',
})
const isToday = computed(() => said.value?.day === said.value?.today)
const name = computed(() => (said.value ? shortDay(said.value.day, said.value.today) : ''))
useTitle(() => said.value && `Daily log, ${name.value}`)

/** Today's is at the screen's own address. */
const addressOf = (day: string) => (day === said.value?.today ? pageIn(props.level, 'daily') : pageIn(props.level, 'daily', day))
const open = (day: string) => router.push(addressOf(day))
async function openToday(): Promise<void> {
  if (props.day) return void await router.push(pageIn(props.level, 'daily'))
  shown.value = null // it is at the address already, and another day began
  await now()
}
/** Why there is no next one. */
const noNext = computed(() => (isToday.value ? 'Tomorrow’s log opens tomorrow, from the template' : 'No later day has a log yet'))

/** To the trash with it, while it is as it was started. */
async function takeBack(level: string, id: string): Promise<void> {
  await flushed(level, id)
  await stillSo(level, 'documents', id, NEW)
  await post(inLevel(level, 'documents', id, 'delete')).finally(now)
}
const { alone, making } = useOneAtATime()
const start = () => alone(async () => {
  let done: Started | undefined
  const { level } = props
  if (await attempt(async () => (done = await post<Started>(inLevel(level, 'daily', 'start'), {}))) && done) {
    const { id, day, made } = done
    madeNow(id)
    shown.value = day // another one when it began just now
    if (made) changed('Started today’s log from the daily log template (docs.daily).', { level, back: () => takeBack(level, id) })
    else tell('Today’s log was started elsewhere already: this is it.')
  }
  await now()
})
const { change, making: restoring } = useDocumentChanges(() => props.level, now)
const restore = (as_?: string) => change(said.value?.id ?? '', ['restore', as_ ? { as_ } : {}], () => ({
  text: `The log of ${name.value} is back (docs.restore).`, back: ['delete'], left: { status: 'active' },
}))
const fixed = computed(() => notActive(props.level) ?? making.value ?? restoring.value)

// what had the focus goes with the log, or with what stood in its place
const previous = useTemplateRef('previous')
followLost(() => `${said.value?.id} ${said.value?.status}`, () => previous.value)
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'knowledge')">Knowledge base</RouterLink><span>›</span><span>daily log</span></div>
    <ErrorBox v-if="failure" :issue="failure" />
    <div class="row">
      <h1 class="grow">{{ said ? longDay(said.day) : 'Daily log' }}</h1>
      <template v-if="said">
        <KeyButton ref="previous" keys="Alt+P" :unavailable="said.previous ? null : 'No earlier day has a log'" @press="open(said.previous!)"><ShapeIcon shape="back" />Previous</KeyButton>
        <KeyButton keys="Alt+O" :look="isToday ? undefined : 'main'" :unavailable="isToday ? 'This is today' : null" @press="openToday">Today</KeyButton>
        <KeyButton keys="Alt+F" :unavailable="said.next ? null : noNext" @press="open(said.next!)">Next<ShapeIcon shape="forward" /></KeyButton>
      </template>
      <KeyButton v-else-if="failure" keys="Alt+O" look="main" @press="openToday">Today</KeyButton>
    </div>
    <template v-if="said">
      <p v-if="!isToday && !day" class="warnings">A new day began while this page was open: today is {{ longDay(said.today) }}. This is still the log of {{ longDay(said.day) }}.</p>
      <nav class="days" aria-label="Days">
        <span class="muted small">{{ monthsOf(said.days.map((one) => one.day)) }}</span>
        <template v-for="one in said.days" :key="one.day">
          <RouterLink v-if="one.id" class="day" :to="addressOf(one.day)" :aria-current="one.day === said.day ? 'date' : undefined">{{ stripDay(one.day) }}<span v-if="one.day === said.today" class="hidden">, today</span></RouterLink>
          <span v-else class="day none" :class="{ shown: one.day === said.day }" title="No log this day">{{ stripDay(one.day) }}<span class="hidden">, no log</span></span>
        </template>
        <span class="muted small days-note">Grey days have no log</span>
      </nav>
      <template v-if="said.id && said.status === 'trashed'">
        <TrashNote :title="said.title ?? ''" :until="said.restore_by" :unavailable="fixed" @restore="restore" />
        <EmptyState v-if="isToday" title="Today’s log is in the trash">
          <span>Restore it, or start another one: the one in the trash is no daily log any more then.</span>
          <KeyButton keys="Alt+M" :unavailable="fixed" @press="start">Start another log for today</KeyButton>
        </EmptyState>
      </template>
      <DayLog v-else-if="said.id" :id="said.id" :key="said.id" :level="level" :day="said" :look="now" :failing="!!failure" />
      <EmptyState v-else-if="isToday" title="No log for today yet">
        <span>It starts from the daily log template{{ said.previous ? `, and offers the unticked lines of your last log, ${shortDay(said.previous, said.today)}` : '' }}.</span>
        <KeyButton keys="Alt+M" look="main" :unavailable="fixed" @press="start">Start today’s log</KeyButton>
      </EmptyState>
      <EmptyState v-else :title="said.day > said.today ? 'That day is still to come' : 'No log on that day'">
        <span>{{ said.day > said.today ? 'Its log opens on the day itself, from the template.' : 'A log is made on its own day. Previous and Next step over the days without one.' }}</span>
      </EmptyState>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the daily log…</p>
  </section>
</template>
