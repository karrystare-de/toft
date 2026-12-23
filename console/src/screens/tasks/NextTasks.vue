<script setup lang="ts">
// What the page starts with: what is late or due today, and beside it what waits on others.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { near } from '../../days'
import { notActive, pageIn } from '../../levels'
import { visible } from '../../text'
import DuePill from './DuePill.vue'
import { useTaskFocus } from './focus'
import { inOrder, isClosed, kindOf, type Task, titleOf } from './tasks'

const props = defineProps<{
  level: string; tasks: Task[]; today: string
  /** Why nothing of it can be changed here. */
  fixed: (task: Task) => string | null
  making: string | null
}>()
const emit = defineEmits<{ done: [task: Task]; later: [task: Task] }>()
const FIRST = 8 // rows, until the reader asks for the others

const left = computed(() => props.tasks.filter((task) => !isClosed(task)).sort(inOrder))
const next = computed(() => left.value.filter((task) => task.status !== 'waiting' && ['late', 'today'].includes(kindOf(task, props.today))))
const waits = computed(() => left.value.filter((task) => task.status === 'waiting'))
const all = ref({ next: false, waits: false })
const line = computed(() => {
  const late = next.value.filter((task) => kindOf(task, props.today) === 'late').length
  const now = next.value.length - late
  return next.value.length ? [late ? `${late} late` : '', now ? `${now} due today` : 'nothing due today'].filter(Boolean).join(', ') : ''
})
const after = computed(() => left.value.find((task) => task.status !== 'waiting' && !task.parent_id && !!task.due && task.due > props.today))
const about = (task: Task) =>
  [task.part_of && `part of ${visible(task.part_of)}`, task.repeats && `repeats ${task.repeats}`].filter(Boolean).join(' · ')
const box = useTemplateRef('box')
useTaskFocus(() => box.value)
</script>

<template>
  <div class="cards">
    <section ref="box" class="card double rows" tabindex="-1" aria-label="Next">
      <div class="row tight"><h2>Next</h2><span class="muted">{{ line }}</span></div>
      <div v-for="task in all.next ? next : next.slice(0, FIRST)" :key="task.id" class="next" :data-task="task.id">
        <input
          type="checkbox" :checked="false" :disabled="!!fixed(task)" :title="fixed(task) ?? 'Mark it done'" :aria-label="`Mark done: ${titleOf(task)}`"
          @click.prevent="emit('done', task)"
        >
        <div class="grow">
          <RouterLink class="plain strong" :to="pageIn(level, 'tasks', task.id)">{{ titleOf(task) }}</RouterLink>
          <template v-if="task.read_only">{{ ' ' }}<LevelDot personal read-only /></template>
          <div v-if="about(task)" class="muted small">{{ about(task) }}</div>
        </div>
        <DuePill :task="task" :today="today" />
        <KeyButton alike small :unavailable="fixed(task) ?? making" @press="emit('later', task)">Tomorrow<span class="hidden">: move {{ titleOf(task) }} to tomorrow</span></KeyButton>
      </div>
      <div v-if="next.length > FIRST"><KeyButton alike small @press="all.next = !all.next">{{ all.next ? 'Show fewer' : `Show ${next.length - FIRST} more` }}</KeyButton></div>
      <p v-if="!next.length">
        {{ notActive(level) && !left.length ? 'Nothing is open here.' : 'Nothing is late or due today.' }}
        <RouterLink v-if="after?.due" :to="pageIn(level, 'tasks', after.id)">Next comes “{{ titleOf(after) }}”, due {{ near(after.due, today) }}.</RouterLink>
      </p>
    </section>
    <section class="card rows" aria-label="Waiting on others">
      <h2>Waiting on others</h2>
      <div v-for="task in all.waits ? waits : waits.slice(0, FIRST)" :key="task.id" class="next">
        <div class="grow">
          <RouterLink class="plain strong" :to="pageIn(level, 'tasks', task.id)">{{ titleOf(task) }}</RouterLink>
          <template v-if="task.read_only">{{ ' ' }}<LevelDot personal read-only /></template>
          <div class="muted small">{{ task.waiting_for ? `for ${visible(task.waiting_for)}` : 'It does not say for whom yet.' }}</div>
        </div>
      </div>
      <div v-if="waits.length > FIRST"><KeyButton alike small @press="all.waits = !all.waits">{{ all.waits ? 'Show fewer' : `Show ${waits.length - FIRST} more` }}</KeyButton></div>
      <p v-if="!waits.length">Nothing is waiting on anyone.</p>
    </section>
  </div>
</template>
