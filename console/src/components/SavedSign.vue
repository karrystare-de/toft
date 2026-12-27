<script setup lang="ts">
// Whether what was typed is kept, as a sign before the words that say it: a tick, a pen while it is
// typed or sent, and a warning. Each has a shape of its own, so none is told by its colour alone.
import ShapeIcon from './ShapeIcon.vue'

export type Look = 'good' | 'busy' | 'bad'
defineProps<{ look: Look }>()
const SHAPES = { good: 'tick', busy: 'pen', bad: 'warning' } as const
</script>

<template><ShapeIcon :shape="SHAPES[look]" :class="`saved-${look}`" /></template>
