<script setup lang="ts">
// Today's daily log: the plan with its ticks and what the tasks that it links to are at, what was
// written in it, and a line to add. The text itself is edited on its own page only. Looking makes
// nothing: the log is made when its reader opens it.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { near, shortDay } from '../../days'
import { useKey } from '../../keys'
import { notActive, pageIn } from '../../levels'
import { visible } from '../../text'
import { openIn } from '../artifacts/address'
import TaskPill from '../tasks/TaskPill.vue'
import { isClosed, lower, many, titleOf } from '../tasks/tasks'
import AddToLog from './AddToLog.vue'
import PartCard from './PartCard.vue'
import type { Part } from './parts'
import { alone, known, leads, standing, unknown, wordsOf } from './plan'
import SaidLine from './SaidLine.vue'
import type { PlanLine } from './shapes'
import { goOnFrom, isSecond, type OnTheWay } from './ticks'

const props = defineProps<{
  level: string; part: Part<'log'>; today: string; making: string | null
  add: (text: string) => Promise<boolean>
  tick: (line: PlanLine) => Promise<boolean>
  /** Whether a line is being ticked, by its `standing`. */
  ticking: OnTheWay
}>()
const emit = defineEmits<{ open: [] }>()
const log = computed(() => props.part.is)
const plan = computed(() => known(log.value?.plan ?? []))
const page = computed(() => pageIn(props.level, 'daily'))
const fixed = computed(() => notActive(props.level) ?? (log.value?.read_only ? 'The log is read-only' : null))
/** Why the box of a line can't be pressed. */
const cannot = (line: PlanLine) => (line.ticked ? 'It is ticked: take that back in the log' : fixed.value ?? unknown(line))
async function press(event: MouseEvent, line: PlanLine): Promise<void> {
  const row = (event.target as HTMLElement).closest<HTMLElement>('[data-row]')
  if (!isSecond(event) && await props.tick(line)) await goOnFrom(row)
}
const does = (line: PlanLine) => (line.closes ? 'Tick it, and mark its task done' : 'Tick it')
/** What of the plan is not here. */
const rest = computed(() => {
  const { has_plan: plan = false, plan_after: after = 0, plan_says_more: says = false, unticked_elsewhere: elsewhere = 0 } = log.value ?? {}
  return [after ? `${many(after, 'more line')}${plan ? ' of the plan' : ''}` : says ? 'the plan says more besides its lines' : '', elsewhere ? `${many(elsewhere, 'unticked line')} elsewhere in it` : ''].filter(Boolean).join(', and ')
})

const adding = useTemplateRef('adding')
useKey(() => (adding.value ? 'add' : undefined), () => adding.value?.start(), { does: () => 'Add a line to the log' })
defineExpose({ note: (text: string) => adding.value?.start(text) })
</script>

<template>
  <PartCard :part="part" title="Today’s daily log" rows="plan">
    <template #head><RouterLink v-if="log?.id" class="small" :to="page">Open the log</RouterLink></template>
    <template v-if="log?.id && log.status === 'trashed'">
      <p class="muted">Today’s log is in the trash. <RouterLink :to="page">Restore it, or start another one</RouterLink>.</p>
    </template>
    <template v-else-if="log?.id">
      <template v-if="log.has_plan || plan.length">
        <div v-if="log.has_plan" class="day-sub">Plan</div>
        <p v-else class="muted small">The log has no part named Plan. These are its lines with a box.</p>
        <div v-for="[id, line] in plan" :key="id" class="day-row is-plan" :class="[`deep-${Math.min(line.deep, 4)}`, { ticked: line.ticked }]" :data-row="id">
          <input
            type="checkbox" :checked="line.ticked" :disabled="!!cannot(line)" :title="cannot(line) ?? does(line)" :aria-label="`${does(line)}: ${visible(wordsOf(line))}`"
            @click.prevent="press($event, line)"
          >
          <div class="grow">
            <span class="day-words"><SaidLine :level="level" :says="line.says" :more="line.more" /></span>
            <template v-for="task in line.tasks ?? []" :key="task.id">
              {{ ' ' }}<TaskPill v-if="leads(line, task.id)" :status="task.status" :title="titleOf(task)" />
              <RouterLink v-else class="plain" :to="openIn(level, { id: task.id, type: 'task' })" :aria-label="`${titleOf(task)}: ${lower(task.status)}`"><TaskPill :status="task.status" :title="titleOf(task)" /></RouterLink><span v-if="task.due && !isClosed(task)" class="muted small"> due {{ near(task.due, today) }}</span>
            </template>
            <span v-if="ticking(standing(line))" class="muted small"> being ticked…</span>
            <div v-if="unknown(line) ?? alone(line)" class="muted small">{{ unknown(line) ?? alone(line) }}</div>
          </div>
        </div>
        <p v-if="!plan.length" class="muted">Nothing is planned. Write the plan in <RouterLink :to="page">the log</RouterLink>, a line of “- [ ]” for each thing.</p>
        <p v-if="rest" class="small" :data-rest="plan.length ? '' : undefined">And <RouterLink :to="page">{{ rest }}</RouterLink>.</p>
      </template>
      <p v-else class="muted">The log has no part named Plan<template v-if="log.unticked_elsewhere">, and <RouterLink :to="page">{{ many(log.unticked_elsewhere, 'unticked line') }}</RouterLink></template>.</p>
      <p v-if="log.offer" class="small"><RouterLink :to="page">{{ many(log.offer.lines, 'unticked line') }} of {{ shortDay(log.offer.day, today) }} to carry over</RouterLink></p>
      <div class="day-sub">Log</div>
      <p v-if="log.log_before" class="small"><RouterLink :to="page">{{ many(log.log_before, 'earlier line') }}</RouterLink></p>
      <div v-for="entry in log.entries" :key="entry.line" class="day-entry"><span class="mono muted">{{ entry.at ?? '' }}</span><span><SaidLine :level="level" :says="entry.says" :more="entry.more" /></span></div>
      <p v-if="!log.entries.length" class="muted">Nothing is written yet.</p>
      <AddToLog v-if="!fixed" ref="adding" :add="add" />
      <p v-else class="muted small">{{ fixed }}.</p>
    </template>
    <template v-else>
      <p class="muted">
        No log for today yet. It starts from the daily log template<template v-if="log?.offer">, and offers the {{ many(log.offer.lines, 'unticked line') }} of your last log, {{ shortDay(log.offer.day, today) }}</template>.
      </p>
      <div><KeyButton act="add" :unavailable="fixed ?? making" @press="emit('open')">Start today’s log</KeyButton></div>
    </template>
  </PartCard>
</template>
