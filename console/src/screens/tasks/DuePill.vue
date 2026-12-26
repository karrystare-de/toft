<script setup lang="ts">
// When a task is due: how many days late, since when it is to chase, today, or its day.
import { computed } from 'vue'
import { dueText, kindOf, type Status } from './tasks'

const props = defineProps<{ task: { status: Status; due: string | null }; today: string }>()
const kind = computed(() => kindOf(props.task, props.today))
</script>

<template>
  <span class="pill" :class="{ 'due-late': kind === 'late', 'due-today': kind === 'today' || kind === 'chase' }">{{ dueText(task, today) }}</span>
</template>
