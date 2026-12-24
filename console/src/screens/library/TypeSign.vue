<script setup lang="ts">
// A sign for the type of a file: its ending, in the colour of its group.
import { computed } from 'vue'
import { visible } from '../../text'
import { COLOURS, groupOf, signOf } from './kinds'

const props = defineProps<{ name: string | null; kind?: string | null; type?: string | null; large?: boolean }>()
const colours = computed(() => {
  const [backgroundColor, color] = COLOURS[groupOf(props.name, props.kind)]
  return { backgroundColor, color }
})
</script>

<template>
  <span class="type-sign" :class="{ large }" :style="colours" :title="type ? visible(type) : undefined">{{ signOf(name) }}</span>
</template>
