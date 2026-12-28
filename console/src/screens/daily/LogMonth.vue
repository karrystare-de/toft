<script setup lang="ts">
// The month of the daily log, small: the days that have a log are bold with a dot under them, and each
// is a link to its log. Tab stops at one day of it, and the arrows walk them all, as in any date grid;
// a day without a log is walked over and opens nothing.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { longDay, longMonth, WEEKDAYS } from '../../days'
import { useKey, useOwnKeys, usePartKeys } from '../../keys'
import { usePoll } from '../../poll'
import { toRow } from '../../rows'
import { askedFor, cellsOf, dayBy, lastOf, monthFrom } from './month'
import type { Day } from './shapes'

const props = defineProps<{ level: string; day: string; today: string
  /** The log of the day that shows. */
  id: string | null
  addressOf: (day: string) => string
}>()
const emit = defineEmits<{ close: [] }>()
useOwnKeys()
useKey(() => 'cancel', () => emit('close'), { does: () => 'Close the month' })
const box = useTemplateRef('box')
const month = ref(props.day.slice(0, 7))
/** Where Tab stops: the day that was walked to last, else the one that shows. */
const stop = ref(props.day)
watch(() => props.day, (day) => {
  month.value = day.slice(0, 7)
  stop.value = day
})
const weeks = computed(() => cellsOf(month.value))
const last = computed(() => lastOf(props.day, props.today))

const logs = shallowRef(new Map<string, string | null>())
const { failure } = usePoll<Day>({
  ask(signal) {
    const days = weeks.value.flat()
    return get(inLevel(props.level, 'daily', 'days'), askedFor(days[0]?.day ?? props.day, days.at(-1)?.day ?? props.day, props.today), signal)
  },
  got: ({ days }) => { logs.value = new Map(days.map(({ day, id }) => [day, id])) },
  every: () => 30_000,
  key: () => `${month.value} ${props.today} ${props.id}`,
  own: 'failure',
})
/** What there is of a day in words, as its look says it to who sees it. */
function saidOf(day: string): string {
  const is = [day === props.today ? 'today' : '', day === props.day ? 'it shows' : '']
  const has = logs.value.get(day) ? 'has a log' : day > props.today ? 'still to come' : logs.value.has(day) ? 'no log' : 'not known yet'
  return [longDay(day), ...is, has].filter(Boolean).join(', ')
}

/** The days are others then: the focus is on none that is taken away, or all of this would close. */
function turnTo(to: string): void {
  if (to !== month.value && box.value?.contains(document.activeElement)) box.value.focus()
  month.value = to
}
function show(by: number): void {
  const to = monthFrom(month.value, by, last.value)
  if (to) turnTo(to)
}
/** The day that Tab stops at, of the month that shows. */
const at = computed(() => (stop.value.startsWith(month.value) ? stop.value : weeks.value.flat().find(({ isOther }) => !isOther)?.day))
async function pressed(event: KeyboardEvent, day: string): Promise<void> {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const to = dayBy(event.key, day)
  if (!to) return
  event.preventDefault()
  event.stopPropagation()
  if (monthFrom(to.slice(0, 7), 0, last.value) === null) return
  turnTo(to.slice(0, 7))
  stop.value = to
  await nextTick()
  await toRow(box.value, to)
}
usePartKeys({
  name: 'In the days', at: () => box.value, later: 'Tab goes to a day.',
  lines: () => [['A day or a week back and on', 'ArrowLeft | ArrowRight | ArrowUp | ArrowDown'], ['The first and the last of the week', 'Home | End'], ['A month back and on', 'PageUp | PageDown'], ['Open its log', 'Enter'], ['Open it in a tab', 'Ctrl+Enter'], ['Open it beside', 'Alt+Enter']],
})
/** A day is one element whether it has a log or not, so that it keeps the focus as that is known. The
 * browser opens one elsewhere with Ctrl, and this stays. */
function taken(event: MouseEvent, day: string, go: (event: MouseEvent) => unknown): void {
  if (!logs.value.get(day)) return
  void go(event)
  if (event.defaultPrevented) emit('close')
}
defineExpose({ focus: () => void (at.value && toRow(box.value, at.value)), hasFocus: () => !!box.value?.contains(document.activeElement) })
</script>

<template>
  <div class="log-month">
    <div class="row tight">
      <b class="grow" aria-live="polite">{{ longMonth(`${month}-01`) }} {{ month.slice(0, 4) }}</b>
      <KeyButton alike small look="icon" label="The month before" :unavailable="monthFrom(month, -1, last) ? null : 'No earlier month has a log'" @press="show(-1)"><ShapeIcon shape="back" /></KeyButton>
      <KeyButton alike small look="icon" label="The month after" :unavailable="monthFrom(month, 1, last) ? null : 'No later month has a log yet'" @press="show(1)"><ShapeIcon shape="forward" /></KeyButton>
    </div>
    <slot />
    <ErrorBox v-if="failure" :issue="failure" />
    <table ref="box" role="grid" tabindex="-1" data-rows="days" data-walks :aria-label="`The days of ${longMonth(`${month}-01`)} ${month.slice(0, 4)}`">
      <thead><tr><th v-for="name in WEEKDAYS" :key="name" scope="col" :abbr="name">{{ name.slice(0, 2) }}</th></tr></thead>
      <tbody>
        <tr v-for="(week, row) in weeks" :key="row">
          <td v-for="({ day: one, isOther }, column) in week" :key="column" role="gridcell" :class="{ 'is-other': isOther }" :aria-selected="one === day">
            <RouterLink v-slot="{ href, navigate }" custom :to="addressOf(one)">
              <a
                v-bind="logs.get(one) ? { href } : { role: 'link', 'aria-disabled': 'true' }"
                class="log-day" :class="{ 'is-log': !!logs.get(one), 'is-today': one === today }" :data-row="one" :tabindex="one === at ? 0 : -1"
                :aria-current="one === day ? 'date' : undefined" :aria-label="saidOf(one)" @click="taken($event, one, navigate)" @keydown="pressed($event, one)"
              >{{ Number(one.slice(8)) }}</a>
            </RouterLink>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
