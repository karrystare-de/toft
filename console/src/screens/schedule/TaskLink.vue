<script setup lang="ts">
// The due date of a task, among the entries: it is none itself, and is moved where the task is.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { openIn } from '../artifacts/address'
import { dueText, isPersonals, type Task, titleOf } from '../tasks/tasks'

const props = defineProps<{ level: string; task: Task; today: string }>()
const said = computed(() => [titleOf(props.task), 'a task', `due ${dueText(props.task, props.today)}`, ...(isPersonals(props.task) ? ['Personal’s'] : [])].join(', '))
</script>

<template>
  <RouterLink class="entry-link is-task" :class="{ 'is-late': task.late }" :to="openIn(level, { id: task.id, type: 'task' })" :aria-label="said" :title="said" draggable="false">{{ titleOf(task) }}</RouterLink>
</template>
