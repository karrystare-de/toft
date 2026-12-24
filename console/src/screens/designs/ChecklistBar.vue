<script setup lang="ts">
// How far a review checklist is: a bar, and the numbers that say the same.
defineProps<{ ticked: number; lines: number }>()
</script>

<template>
  <span class="checklist-bar">
    <svg class="bar" :class="{ done: ticked === lines }" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="8" class="bar-all" /><rect :width="lines ? (100 * ticked) / lines : 0" height="8" /></svg>
    <span class="small">{{ ticked }}<span class="hidden"> of </span><span aria-hidden="true">/</span>{{ lines }}<span class="hidden"> ticked</span></span>
  </span>
</template>
