<script setup lang="ts">
import { type Shape, SHAPES } from './shapes'

defineProps<{ shape: Shape }>()
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path :d="SHAPES[shape]" /></svg>
</template>
