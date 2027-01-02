<script setup lang="ts">
// How a task repeats, one part at a time: each press is a change that Undo takes back. What a part
// leaves open, such as the weekday, the server takes from the day the task is due.
import { computed, ref, watch } from 'vue'
import type { Failure } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { near, WEEKDAYS } from '../../days'
import QuickField from './QuickField.vue'
import { partsOf, ruleOf, untilDay } from './tasks'

const props = defineProps<{
  level: string; rule: string | null; coming: string[]; due: string | null; today: string; fixed: string | null; making: string | null
  /** Give it a rule; '' takes the one it has away. */
  keep: (rule: string, refused?: (failure: Failure) => void) => Promise<boolean>
  /** What it means for what repeats; a task's, when it is left out. */
  note?: string
}>()
const FREQUENCIES = [['', 'does not repeat'], ['DAILY', 'every day'], ['WEEKLY', 'every week'], ['MONTHLY', 'every month'], ['YEARLY', 'every year']] as const
const BYDAY = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
const parts = computed(() => partsOf(props.rule))
const frequency = computed(() => parts.value.FREQ ?? '')
const days = computed(() => parts.value.BYDAY?.split(',') ?? [])
/** How it ends. One that is picked and needs a day, or a number, waits for it (`picked`). */
type End = '' | 'UNTIL' | 'COUNT'
const ENDS = [['', 'never ends'], ['UNTIL', 'ends on a day'], ['COUNT', 'ends after some times']] as const
const picked = ref<End | null>(null)
const end = computed((): End => picked.value ?? (parts.value.UNTIL ? 'UNTIL' : parts.value.COUNT ? 'COUNT' : ''))
watch(() => props.rule, () => { picked.value = null })

const ending = computed(() => ({ UNTIL: parts.value.UNTIL, COUNT: parts.value.COUNT }))
const setFrequency = (to: string) => (to === frequency.value ? undefined : props.keep(to && ruleOf({ FREQ: to, ...ending.value })))
function toggleDay(day: string): void {
  const now = days.value.includes(day) ? days.value.filter((one) => one !== day) : BYDAY.filter((one) => one === day || days.value.includes(one))
  void props.keep(ruleOf({ ...parts.value, BYDAY: now.join(',') }))
}
const lastDay = computed(() => parts.value.BYMONTHDAY === '-1')
const monthDay = computed(() => Number(props.due?.slice(8) ?? (lastDay.value ? 1 : parts.value.BYMONTHDAY ?? 1)))
const setMonthDay = (day: number) => (String(day) === parts.value.BYMONTHDAY ? undefined : props.keep(ruleOf({ ...parts.value, BYMONTHDAY: String(day) })))
function setEnd(to: End): void {
  if (to === end.value) return
  picked.value = to
  if (!to && (parts.value.UNTIL || parts.value.COUNT)) void props.keep(ruleOf({ ...parts.value, UNTIL: '', COUNT: '' }))
}
const keepEnd = (text: string, refused: (failure: Failure) => void) => {
  const other = end.value === 'UNTIL' ? 'COUNT' : 'UNTIL'
  return props.keep(ruleOf({ ...parts.value, [other]: '', [end.value]: text }), refused)
}
const why = computed(() => props.fixed ?? props.making)
const then = computed(() => props.coming.map((day) => near(day, props.today)).join(', '))
</script>

<template>
  <div class="stack part" role="group" aria-label="Repeats">
    <span class="choices-name bare">Repeats</span>
    <div class="row tight">
      <KeyButton v-for="[value, label] in FREQUENCIES" :key="value" alike small look="chip" :current="frequency === value" :unavailable="why" @press="setFrequency(value)">{{ label }}</KeyButton>
    </div>
    <template v-if="frequency">
      <div v-if="frequency === 'WEEKLY'" class="row tight" role="group" aria-label="On which days">
        <KeyButton
          v-for="(day, at) in BYDAY" :key="day" alike small look="chip" :on="days.includes(day)" :unavailable="why ?? (days.length === 1 && days[0] === day ? 'It needs a day' : null)"
          @press="toggleDay(day)"
        >{{ WEEKDAYS[at] }}</KeyButton>
      </div>
      <div v-if="frequency === 'MONTHLY'" class="row tight" role="group" aria-label="Which day of the month">
        <KeyButton alike small look="chip" :current="!lastDay" :unavailable="why" @press="setMonthDay(monthDay)">on day {{ lastDay ? monthDay : parts.BYMONTHDAY }}</KeyButton>
        <KeyButton alike small look="chip" :current="lastDay" :unavailable="why" @press="setMonthDay(-1)">on the last day</KeyButton>
      </div>
      <div class="row tight" role="group" aria-label="When it ends">
        <KeyButton v-for="[value, label] in ENDS" :key="value" alike small look="chip" :current="end === value" :unavailable="why" @press="setEnd(value)">{{ label }}</KeyButton>
      </div>
      <QuickField v-if="end === 'UNTIL'" key="until" :level="level" label="The last day" short :value="parts.UNTIL ? untilDay(parts.UNTIL, today) : ''" placeholder="31 Mar" :fixed="fixed" :keep="keepEnd" />
      <QuickField v-else-if="end === 'COUNT'" key="count" :level="level" label="How many times" short :value="parts.COUNT ?? ''" placeholder="6" :fixed="fixed" :keep="keepEnd" />
      <span v-if="then" class="muted small">Then {{ then }}{{ parts.UNTIL || parts.COUNT ? '' : ', …' }}</span>
      <span v-if="note !== ''" class="muted small">{{ note ?? 'Marking it done makes the next one; this one stays done.' }}</span>
    </template>
  </div>
</template>
