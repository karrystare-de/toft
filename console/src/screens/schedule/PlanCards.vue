<script setup lang="ts">
// Beside a week: when there is an hour free in it, and the tasks that are due with no time set aside.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { shortDay } from '../../days'
import { usePoll } from '../../poll'
import { number, visible } from '../../text'
import { openIn } from '../artifacts/address'
import DuePill from '../tasks/DuePill.vue'
import { type Task, titleOf } from '../tasks/tasks'
import { fullOf } from './schedule'
import type { Plan, Slot } from './shapes'

const props = defineProps<{ level: string; from: string; to: string; today: string; /** Whose entries take time. */ whose: string }>()
const emit = defineEmits<{ slot: [slot: Slot]; find: [task: Task] }>()
const FIRST = 6 // tasks, until their reader asks for the others
const found = shallowRef<{ of: string; plan: Plan } | null>(null)
const { now } = usePoll<{ of: string; plan: Plan }>({
  ask: async (signal) => {
    const of = `${props.from}..${props.to}`
    return { of, plan: await get<Plan>(inLevel(props.level, 'schedule', 'plan'), { when: of }, signal) }
  },
  got: (answer) => { found.value = answer },
  every: () => 60_000,
  key: () => props.from,
})
defineExpose({ now })
const plan = computed(() => (found.value?.of === `${props.from}..${props.to}` ? found.value.plan : null))
const free = computed(() => {
  const days = new Map<string, Slot[]>()
  for (const slot of plan.value?.free.free ?? []) days.set(slot.day, [...days.get(slot.day) ?? [], slot])
  return [...days]
})
const every = ref(false)
const tasks = computed(() => plan.value?.unplanned ?? [])
</script>

<template>
  <div v-if="plan" class="cards">
    <section class="card double free-hours" aria-labelledby="free-hours">
      <div class="row tight"><h2 id="free-hours">Free for an hour or more</h2><span class="muted small">{{ plan.free.hours.replace('-', ' to ') }}, around {{ whose }} entries</span></div>
      <div v-for="[day, slots] in free" :key="day" class="free-day">
        <span>{{ shortDay(day, today) }}</span>
        <span class="row tight">
          <KeyButton v-for="slot in slots" :key="slot.at" alike small class="free-slot" :label="`Set aside ${shortDay(day, today)} ${slot.at} to ${slot.until}, ${slot.length}`" @press="emit('slot', slot)">{{ slot.at }}–{{ slot.until }}</KeyButton>
        </span>
      </div>
      <div v-for="line in fullOf(plan.free.full)" :key="line.from" class="muted small">{{ shortDay(line.from, today) }}{{ line.to === line.from ? '' : ` to ${shortDay(line.to, today)}` }}: {{ visible(line.why) }}</div>
      <span v-if="!free.length && !plan.free.full.length" class="muted">None of these days is one you work on (<code>free_days</code>).</span>
    </section>
    <section class="card double" aria-labelledby="no-time-yet">
      <div class="row tight"><h2 id="no-time-yet">Due with no time set aside</h2><span class="muted small">by {{ shortDay(to, today) }}, or late</span></div>
      <div v-for="task in every ? tasks : tasks.slice(0, FIRST)" :key="task.id" class="row" :data-row="task.id">
        <RouterLink class="plain grow" :to="openIn(level, { id: task.id, type: 'task' })">{{ titleOf(task) }}</RouterLink>
        <DuePill :task="task" :today="today" />
        <KeyButton alike small @press="emit('find', task)">Find an hour<span class="hidden"> for {{ titleOf(task) }}</span></KeyButton>
      </div>
      <div v-if="!every && tasks.length > FIRST"><KeyButton alike small @press="every = true">Show all {{ number(tasks.length) }}</KeyButton></div>
      <span v-if="!tasks.length" class="muted">Every task that is due by then has its time.</span>
    </section>
  </div>
</template>
