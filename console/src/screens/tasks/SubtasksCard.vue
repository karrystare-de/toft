<script setup lang="ts">
// A task's subtasks, one level deep, and a line that adds one.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { useTaskFocus } from './focus'
import { dueText, isClosed, kindOf, lower, many, titleOf, type Whole } from './tasks'

type Sub = Whole['subtasks'][number]
const props = defineProps<{
  level: string; task: Whole; today: string; fixed: string | null
  toggle: (task: Sub) => Promise<boolean>
  add: (title: string) => Promise<boolean>
}>()
const line = computed(() => {
  const { subtasks, part_of } = props.task
  if (!subtasks.length) return part_of ? '' : 'none'
  return `${subtasks.filter(({ status }) => status === 'done').length} of ${subtasks.length} done`
})
const about = (sub: Sub) => [
  sub.status === 'open' ? '' : lower(sub.status),
  sub.due && !isClosed(sub) ? `due ${dueText(sub, props.today)}` : '',
  sub.repeats && !isClosed(sub) ? `repeats ${sub.repeats}` : '',
].filter(Boolean).join(', ')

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
const idOf = (sub: Sub) => (props.task.read_only && !sub.id.startsWith('personal:') ? `personal:${sub.id}` : sub.id)
const box = useTemplateRef('box')
useTaskFocus(() => box.value)
</script>

<template>
  <section ref="box" class="card" tabindex="-1" aria-label="Subtasks">
    <div class="row tight"><h2>Subtasks</h2><span class="muted">{{ line }}</span></div>
    <div v-for="sub in task.subtasks" :key="sub.id" class="row sub" :data-task="sub.id">
      <input
        type="checkbox" :checked="sub.status === 'done'" :disabled="!!fixed" :title="fixed ?? undefined" :aria-label="`${isClosed(sub) ? 'Open again' : 'Mark done'}: ${titleOf(sub)}`"
        @click.prevent="toggle(sub)"
      >
      <RouterLink class="grow plain" :class="{ muted: isClosed(sub) }" :to="pageIn(level, 'tasks', idOf(sub))">{{ titleOf(sub) }}</RouterLink>
      <span class="small" :class="kindOf(sub, today) === 'late' ? 'high' : 'muted'">{{ about(sub) }}</span>
    </div>
    <p v-if="task.part_of" class="muted">Subtasks go one level deep. To split this one, add subtasks to “{{ visible(task.part_of.title) }}”.</p>
    <div v-else-if="!fixed" class="row">
      <input ref="field" v-model="typed" type="text" class="line grow" aria-label="Add a subtask" placeholder="Add a subtask, Enter saves" maxlength="200" autocomplete="off" @keydown.enter.prevent="send">
      <KeyButton keys="Alt+S" @press="send">Add</KeyButton>
    </div>
    <span v-if="task.subtasks.length > 1" class="hidden">{{ many(task.subtasks.length, 'subtask') }}</span>
  </section>
</template>
