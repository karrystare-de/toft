<script setup lang="ts">
const SHAPES = {
  back: 'M15 6l-6 6 6 6',
  forward: 'M9 6l6 6-6 6',
  search: 'M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0M20 20l-3.5-3.5',
  plus: 'M12 5v14M5 12h14',
}
defineProps<{ shape: keyof typeof SHAPES }>()
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path :d="SHAPES[shape]" /></svg>
</template>
