<script setup lang="ts">
// The tasks that are due today or carried over, the level's and, in a tenant, Personal's read-only
// beside them. A task that waits for somebody stands here once its day has come: whom to chase. One
// that is about a pipeline or a preset says how that ran last, and has it run.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import { useKey } from '../../keys'
import { notActive, pageIn, withQuery } from '../../levels'
import { asItIs } from '../../looking'
import { inRow, toRow } from '../../rows'
import { number } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import DuePill from '../tasks/DuePill.vue'
import { chase, isPersonals, partOf, titleOf } from '../tasks/tasks'
import PartCard from './PartCard.vue'
import type { Part } from './parts'
import RanLast from './RanLast.vue'
import type { About, DueTask } from './shapes'
import type { OnTheWay } from './ticks'

const props = defineProps<{
  level: string; part: Part<'tasks'>; today: string
  /** Why nothing of it can be changed here. */
  fixed: (task: DueTask) => string | null
  /** Why one can't be moved to another day now. */
  making: (id: string) => string | null
  /** Whether a task is being marked done, by its id. */
  ticking: OnTheWay
}>()
const emit = defineEmits<{ done: [task: DueTask]; later: [task: DueTask]; run: [of: About, task: DueTask] }>()
const FIRST = 8 // rows, until the reader asks for the others

const all = ref(false)
useKept('the day: all tasks', all)
const due = computed(() => props.part.is?.due ?? [])
const shown = computed(() => (all.value ? due.value : due.value.slice(0, FIRST)))
const cut = computed(() => (props.part.is?.total ?? 0) - due.value.length)
const count = computed(() => {
  const { late = 0, total = 0, to_chase: waiting = 0 } = props.part.is ?? {}
  const now = total - late - waiting
  return [late ? `${number(late)} late` : '', now ? `${number(now)} due today` : '', waiting ? `${number(waiting)} to chase` : ''].filter(Boolean).join(', ')
})
/** What stands under what is to do: the task itself, for one whose somebody is to be chased. */
const about = (task: DueTask) =>
  [chase(task, props.today) && titleOf(task), partOf(task), task.repeats && `repeats ${task.repeats}`].filter(Boolean).join(' · ')

const card = useTemplateRef('card')
const tomorrow = inRow('tomorrow')
useKey(() => 'tomorrow', tomorrow.press, tomorrow)
useKey(() => (due.value.length ? 'intoNext' : undefined), () => void toRow(card.value?.box), { does: () => 'To what is late or due today' })
</script>

<template>
  <PartCard ref="card" :part="part" title="Tasks due or carried over" :count="count" rows="due">
    <template #head><KeyHint v-if="due.length" act="intoNext" said /></template>
    <div v-for="task in shown" :key="task.id" class="day-row" :data-row="task.id">
      <input
        type="checkbox" :checked="false" :disabled="!!fixed(task)" :title="fixed(task) ?? 'Mark it done'" :aria-label="`Mark done: ${titleOf(task)}`"
        @click.prevent="emit('done', task)"
      >
      <div class="grow">
        <RouterLink class="plain strong" :to="openIn(level, { id: task.id, type: 'task' })">{{ chase(task, today) || titleOf(task) }}</RouterLink>
        <template v-if="isPersonals(task)">{{ ' ' }}<LevelDot personal /></template>
        <span v-if="ticking(task.id)" class="muted small"> being marked done…</span>
        <div v-if="about(task)" class="muted small">{{ about(task) }}</div>
        <p v-if="task.runs === null" class="muted small">What it links to can’t be told now.</p>
        <RanLast v-for="(of, at) in task.runs ?? []" :key="of.id" :level="level" :of="of" :first="!at" :fixed="fixed(task)" @run="emit('run', of, task)" />
      </div>
      <DuePill :task="task" :today="today" />
      <KeyButton in-row="tomorrow" small :unavailable="fixed(task) ?? (ticking(task.id) ? 'It is being marked done' : making(task.id))" @press="emit('later', task)">Tomorrow<span class="hidden">: move {{ titleOf(task) }} to tomorrow</span></KeyButton>
    </div>
    <div v-if="due.length > FIRST" :data-rest="all ? undefined : ''"><KeyButton alike small @press="all = !all">{{ all ? 'Show fewer' : `Show ${due.length - FIRST} more` }}</KeyButton></div>
    <p v-if="cut > 0" class="small" :data-rest="due.length > FIRST ? undefined : ''">And <RouterLink :to="withQuery(pageIn(level, 'tasks'), { show: 'list' })">{{ cut }} more in Tasks</RouterLink>.</p>
    <p v-if="!due.length && part.whole" class="muted">
      Nothing is late or due today.
      <template v-if="!notActive(level)">Give a task a day in <RouterLink :to="pageIn(level, 'tasks')">Tasks</RouterLink>, or capture one that ends in “today”.</template>
    </p>
    <div v-else-if="due.length"><RouterLink class="button small" :to="asItIs(pageIn(level, 'tasks'))">All tasks</RouterLink></div>
  </PartCard>
</template>
