<script setup lang="ts">
// The buttons of a project. Each starts an operation, and says so while that runs; what comes of it
// is under them (`CallsCard.vue`).
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { visible } from '../../text'
import { useKept } from '../../visits'
import type { Calls } from '../calls/calls'
import { MORE, type More, READS } from './acts'
import MoreMenu from './MoreMenu.vue'
import type { Project } from './shapes'
import { wordsOf } from './words'

const props = defineProps<{ project: Project; calls: Calls }>()
/** `form`: one that takes something first; `would`: one that says first what it would do. */
const emit = defineEmits<{ form: [entry: More]; would: [what: 'reset' | 'update'] }>()
const { calls } = props
const level = calls.level
const start = (operation: string, says: string, params: Record<string, unknown> = {}) =>
  void calls.begin(operation, { scope: props.project.scope, ...params }, says)
const why = (operation: string) => (READS.has(operation) ? null : notActive(level)) ?? calls.busy(operation)

// kept for who comes back to the page, in its memory alone: the words may be of anything
const typed = shallowRef('')
useKept('the words for a test', typed)
const wrong = ref(false)
const field = useTemplateRef('field')
async function test(): Promise<void> {
  const args = wordsOf(typed.value)
  wrong.value = !args
  if (args) return start('storage.test', args.length ? `Test ${typed.value.trim()}` : 'Test', args.length ? { args } : {})
  await nextTick()
  field.value?.focus()
}
const reportOnly = ref(false)
const format = () => start('storage.format', reportOnly.value ? 'Format, report only' : 'Format', reportOnly.value ? { check_: true } : {})

const tasks = computed(() => (props.project.tasks ?? []).filter((task) => !task.default))
const picked = ref('')
const task = computed(() => (tasks.value.some(({ name }) => name === picked.value) ? picked.value : tasks.value[0]?.name ?? ''))
const noTask = computed(() => (!props.project.tasks ? 'Its pyproject.toml can’t be read' : tasks.value.length ? null : 'It has no other task: add one under [tool.toft.tasks] in its pyproject.toml'))
const DEBUG: More = { label: 'Debug a task…', keys: '', operation: 'storage.debug', says: 'Debug', form: { act: 'Start and wait', shown: ['task'] } }
/** A reset takes the venv from under what runs in it. */
const inUse = computed(() => {
  const [one] = calls.going.value
  return one ? `${one.says} runs in it: wait for it, or cancel it` : null
})
function pick(entry: More): void {
  if (entry.form) emit('form', entry)
  else start(entry.operation, entry.says)
}
</script>

<template>
  <section class="card" aria-label="What to do with it">
    <div class="row">
      <KeyButton keys="Alt+L" :unavailable="why('storage.lint')" @press="start('storage.lint', 'Lint')">Lint</KeyButton>
      <span class="row tight">
        <KeyButton keys="Alt+F" :unavailable="why('storage.format')" @press="format">Format</KeyButton>
        <label class="labelled small"><input v-model="reportOnly" type="checkbox"> report only</label>
      </span>
      <span class="row tight">
        <input ref="field" v-model="typed" class="project-words" :aria-invalid="wrong" aria-label="Words for the test" maxlength="500" placeholder="-k name" autocomplete="one-time-code" form="nowhere" @input="wrong = false">
        <KeyButton keys="Alt+S" :unavailable="why('storage.test')" @press="test">Test</KeyButton>
      </span>
      <span class="row tight">
        <select v-if="tasks.length" :value="task" aria-label="Task" @change="picked = ($event.target as HTMLSelectElement).value">
          <option v-for="one in tasks" :key="one.name" :value="one.name" :title="visible(one.command)">{{ visible(one.name) }}</option>
        </select>
        <KeyButton keys="Alt+R" :unavailable="noTask ?? why('storage.run')" @press="start('storage.run', `Run ${task}`, { task })">Run {{ visible(task) || 'a task' }}</KeyButton>
      </span>
      <KeyButton keys="Alt+B" :unavailable="why('storage.debug')" @press="emit('form', DEBUG)">Debug a task…</KeyButton>
    </div>
    <p v-if="wrong" class="small project-bad" role="alert">A quote in the words for the test is not closed: close it, or take it out.</p>
    <div class="row">
      <KeyButton keys="Alt+U" :unavailable="why('storage.build')" @press="start('storage.build', 'Build')">Build</KeyButton>
      <KeyButton keys="Alt+I" :unavailable="why('storage.project_update')" @press="emit('would', 'update')">Update from template…</KeyButton>
      <KeyButton keys="Alt+W" :unavailable="why('storage.project_reset') ?? inUse" @press="emit('would', 'reset')">Reset…</KeyButton>
      <MoreMenu :entries="MORE" :why="(entry) => why(entry.operation)" @pick="pick" />
    </div>
  </section>
</template>
