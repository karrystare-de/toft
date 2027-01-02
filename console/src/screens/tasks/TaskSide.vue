<script setup lang="ts">
// A task's status, day, priority and rule. Each is a press, or a line that is typed: the arrows of
// a list would make a change at each step.
import { computed } from 'vue'
import type { Failure } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { monday, monthDay, plus } from '../../days'
import QuickField from './QuickField.vue'
import RepeatField from './RepeatField.vue'
import { NAMES, PRIORITIES, type Status, STATUSES, type Whole } from './tasks'

type Refused = (failure: Failure) => void
const props = defineProps<{
  level: string; task: Whole; today: string; fixed: string | null; making: string | null
  set: (to: Status) => Promise<boolean>
  /** Change one thing of it, in its turn: `none` takes a day or a rule away. */
  update: (asked: Record<string, string>, refused?: Refused, began?: string) => Promise<boolean>
}>()
const why = computed(() => props.fixed ?? props.making)
const days = computed(() => [
  ['Today', props.today], ['Tomorrow', plus(props.today, 1)], ['Next Monday', plus(monday(props.today), 7)], ['No date', null],
] as const)
const dueOn = (day: string | null) => (day === props.task.due ? undefined : props.update({ due: day ?? 'none' }))
const keepDue = (text: string, refused: Refused, began: string) => props.update({ due: text || 'none' }, refused, began)
const keepWaiting = (text: string, refused: Refused, began: string) => props.update({ waiting_for: text }, refused, began)
const keepRule = (rule: string, refused?: Refused) => props.update({ repeat: rule || 'none' }, refused)
</script>

<template>
  <section class="card" aria-label="Status, dates and priority">
    <div class="stack part" role="group" aria-label="Status">
      <span class="choices-name bare">Status</span>
      <div class="row tight">
        <KeyButton v-for="status in STATUSES" :key="status" alike small look="chip" :current="task.status === status" :unavailable="why" @press="task.status === status || set(status)">{{ NAMES[status] }}</KeyButton>
      </div>
      <QuickField v-if="task.status === 'waiting'" :level="level" label="Waiting for" :value="task.waiting_for ?? ''" placeholder="Waiting for whom, since when" :fixed="fixed" :keep="keepWaiting" />
    </div>
    <div class="stack part" role="group" aria-label="Due">
      <span class="choices-name bare">Due</span>
      <QuickField :level="level" label="Due" :value="task.due ? monthDay(task.due, today) : ''" placeholder="no date: 24 Dec, fri, tomorrow" :maxlength="40" :fixed="fixed" :keep="keepDue" />
      <div class="row tight">
        <KeyButton v-for="[label, day] in days" :key="label" alike small look="chip" :current="task.due === day" :unavailable="why" @press="dueOn(day)">{{ label }}</KeyButton>
      </div>
    </div>
    <div class="stack part" role="group" aria-label="Priority">
      <span class="choices-name bare">Priority</span>
      <div class="row tight">
        <KeyButton v-for="each in PRIORITIES" :key="each" alike small look="chip" :current="task.priority === each" :unavailable="why" @press="task.priority === each || update({ priority: each })">{{ each }}</KeyButton>
      </div>
    </div>
    <RepeatField :level="level" :rule="task.repeat" :coming="task.coming" :due="task.due" :today="today" :fixed="fixed" :making="making" :keep="keepRule" />
    <slot />
  </section>
</template>
