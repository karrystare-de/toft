<script setup lang="ts">
// What comes next in an initiative: its tasks to do, the soonest first, and a line that adds one.
import { computed, onMounted, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { focusFrom } from '../../focus'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import DuePill from '../tasks/DuePill.vue'
import { useTaskFocus } from '../tasks/focus'
import { closedDay, fixedAt, isClosed, isPersonals, lower, many, titleOf } from '../tasks/tasks'
import { wasMadeNow } from './fresh'
import { isEnded, tally, type TaskLine, type Whole } from './initiatives'

const props = defineProps<{
  level: string; one: Whole; today: string
  /** Why nothing of it can be changed here. */
  fixed: string | null
  toggle: (task: TaskLine) => Promise<boolean>
  add: (title: string) => Promise<boolean>
}>()
const FIRST = 5 // tasks, until the reader asks for the others

const left = computed(() => props.one.tasks.filter((task) => !isClosed(task)))
const closed = computed(() => props.one.tasks.filter(isClosed))
const all = ref(false)
const shown = computed(() => (all.value ? [...left.value, ...closed.value] : left.value.slice(0, FIRST)))
const rest = computed(() => Math.max(0, left.value.length - FIRST))
const more = computed(() => [rest.value ? `${rest.value.toLocaleString('en')} more` : '', closed.value.length ? `${closed.value.length.toLocaleString('en')} done or dropped` : ''].filter(Boolean).join(' and '))
const line = computed(() => {
  if (left.value.length) return `${tally(props.one)}${props.one.tasks_late ? `, ${props.one.tasks_late} late` : ''}`
  return closed.value.length ? `${many(closed.value.length, 'task')} closed` : ''
})
const none = computed(() => {
  if (isEnded(props.one)) return `Nothing is open.${props.fixed ? '' : ' Archive it when you no longer want it in the list.'}`
  if (closed.value.length) return `Nothing is open.${props.fixed ? '' : ' Is it done, or what comes next?'}`
  return `It has no task yet.${props.fixed ? '' : ' What is the first thing to do?'}`
})
const about = (task: TaskLine) => {
  if (isClosed(task)) return ''
  if (task.status === 'waiting') return task.waiting_for ? `waits for ${visible(task.waiting_for)}` : 'It does not say for whom it waits.'
  return task.subtasks ? `${task.subtasks_done} of ${task.subtasks} subtasks done` : ''
}
/** A tenant's initiative may have one of personal's tasks: that changes in Personal alone. */
const stopped = (task: TaskLine) => props.fixed ?? fixedAt(props.level, { id: task.id, read_only: isPersonals(task) })

const typed = ref('')
const field = useTemplateRef('field')
/** Several can be typed one after the other: the field is free at once, and a title that was
 * refused comes back to it. */
async function send(): Promise<void> {
  field.value?.focus()
  const title = typed.value.trim()
  if (!title) return
  typed.value = ''
  if (!await props.add(title)) typed.value = [title, typed.value].filter(Boolean).join(' ')
}
onMounted(() => { if (wasMadeNow(props.one.id)) focusFrom(field.value) })
const box = useTemplateRef('box')
useTaskFocus(() => box.value)
</script>

<template>
  <section ref="box" class="card double rows" tabindex="-1" aria-label="Next">
    <div class="row tight"><h2>Next</h2><span class="muted">{{ line }}</span></div>
    <div v-for="task in shown" :key="task.id" class="next" :data-task="task.id">
      <input
        type="checkbox" :checked="task.status === 'done'" :disabled="!!stopped(task)" :title="stopped(task) ?? undefined" :aria-label="`${isClosed(task) ? 'Open again' : 'Mark done'}: ${titleOf(task)}`"
        @click.prevent="toggle(task)"
      >
      <div class="grow">
        <RouterLink class="plain strong" :class="{ muted: isClosed(task) }" :to="pageIn(level, 'tasks', task.id)">{{ titleOf(task) }}</RouterLink>
        <template v-if="isPersonals(task) && !isPersonals(one)">{{ ' ' }}<LevelDot personal read-only /></template>
        <div v-if="about(task)" class="muted small">{{ about(task) }}</div>
      </div>
      <span v-if="isClosed(task)" class="muted small">{{ lower(task.status) }} {{ closedDay(task, today) }}</span>
      <DuePill v-else :task="task" :today="today" />
    </div>
    <p v-if="!shown.length">{{ none }}</p>
    <div v-if="all || more"><KeyButton alike small @press="all = !all">{{ all ? 'Show only what is next' : `Show ${more}` }}</KeyButton></div>
    <div v-if="!fixed" class="row">
      <input ref="field" v-model="typed" type="text" class="line grow" aria-label="Add a task to it" :placeholder="one.tasks.length ? 'Add a task to it, Enter saves' : 'Its first task, Enter saves'" maxlength="200" autocomplete="one-time-code" form="nowhere" @keydown.enter.prevent="send">
      <KeyButton keys="Alt+S" @press="send">Add</KeyButton>
    </div>
  </section>
</template>
