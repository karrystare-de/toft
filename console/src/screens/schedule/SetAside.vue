<script setup lang="ts">
// An hour for a task: the first that is free, or an earlier or a later one, and how long it is.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { get, inLevel } from '../../api'
import type { Change } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { daysTo, plus, shortDay } from '../../days'
import { usePartKeys } from '../../keys'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { dueText, type Task, titleOf } from '../tasks/tasks'
import { saidOfNew } from './changes'
import { lengthOf, minutesOf, startsIn, timeOf } from './schedule'
import type { Changed, Free } from './shapes'

const props = defineProps<{ level: string; task: Task; today: string; change: Change }>()
const emit = defineEmits<{ done: [] }>()
const LENGTHS = [30, 60, 120]
const AHEAD = 13 // days after today, or after its due day when that is later
const minutes = ref(60)
const at = ref(0)
const found = shallowRef<{ of: number; free: Free } | null>(null)
const until = computed(() => plus(props.task.due && props.task.due > props.today ? props.task.due : props.today, AHEAD))
const { failure } = usePoll<{ of: number; free: Free }>({
  ask: async (signal) => {
    const of = minutes.value
    return { of, free: await get<Free>(inLevel(props.level, 'schedule', 'free'), { when: `${props.today}..${until.value}`, length: lengthOf(of) }, signal) }
  },
  got: (answer) => {
    at.value = 0
    found.value = answer
  },
  every: () => null,
  key: () => minutes.value,
  own: 'failure',
})
const starts = computed(() => (found.value?.of === minutes.value ? startsIn(found.value.free.free, minutes.value) : null))
const start = computed(() => starts.value?.[at.value] ?? null)
const title = computed(() => (start.value ? `${shortDay(start.value.day, props.today)} ${start.value.at}–${timeOf(minutesOf(start.value.at) + minutes.value)} for “${titleOf(props.task)}”` : `An hour for “${titleOf(props.task)}”`))
/** What its due day makes of that hour. */
const due = computed(() => {
  const { due: day } = props.task
  if (!day) return ''
  const late = start.value && start.value.day > day && day >= props.today
  return `It is ${day < props.today ? dueText(props.task, props.today) : `due ${dueText(props.task, props.today)}`}.${late ? ` That is ${daysTo(day, start.value?.day ?? day) === 1 ? 'a day' : `${daysTo(day, start.value?.day ?? day)} days`} after it is due.` : ''}`
})
const box = useTemplateRef('box')
usePartKeys({ name: 'In the question', at: () => box.value, later: 'It has the focus when it opens.', lines: () => [['An earlier hour, or a later one', 'ArrowLeft | ArrowRight']] })
function step(by: number): void {
  if (starts.value?.[at.value + by]) at.value += by
}
async function setAside(): Promise<void> {
  const { value: to } = start
  if (!to) return
  const done = await props.change<Changed>(['schedule', 'create'], {
    title: props.task.title, kind: 'time_block', day: to.day, at: to.at, length: lengthOf(minutes.value), about: [props.task.id],
  }, saidOfNew)
  if (done) emit('done')
}
const cannot = computed(() => (start.value ? null : starts.value ? 'No time that long is free' : 'toft looks for what is free'))
</script>

<template>
  <div ref="box" class="set-aside" @keydown.left.exact.prevent="step(-1)" @keydown.right.exact.prevent="step(1)">
    <ConfirmBox :title="title" keep="Leave it" does="Set it aside" :cannot="cannot" @keep="emit('done')" @act="setAside">
      <span>{{ due }}</span>
      <ErrorBox v-if="failure" :issue="failure" />
      <span v-else-if="starts && !starts.length">Nothing of {{ lengthOf(minutes) }} is free until {{ shortDay(until, today) }}, {{ visible(found?.free.hours ?? '').replace('-', ' to ') }}. Try a shorter time, or add it by hand.</span>
      <span class="row tight">
        <KeyButton v-for="one in LENGTHS" :key="one" alike small look="chip" :current="one === minutes" @press="minutes = one">{{ lengthOf(one) }}</KeyButton>
        <KeyButton act="previous" small :unavailable="at > 0 ? null : 'This is the first'" @press="step(-1)">An earlier one</KeyButton>
        <KeyButton act="next" small :unavailable="starts?.[at + 1] ? null : 'This is the last'" @press="step(1)">A later one</KeyButton>
      </span>
    </ConfirmBox>
  </div>
</template>
