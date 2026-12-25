<script setup lang="ts">
// The sign of a level: a square of its colour with its number, which is on its key; `plain` without,
// in a row. Its name stands beside it wherever it is. What is round is a run's.
import type { Level } from '../levels'
import { type Signed, toneOf } from '../tones'

const props = defineProps<{ of?: (Signed & Partial<Pick<Level, 'number'>>) | null; plain?: boolean }>()
const number = () => (props.of === null ? 0 : props.of?.number)
</script>

<template>
  <span class="level-square" :class="[toneOf(of), { plain }]">{{ plain ? '' : number() }}</span>
</template>
