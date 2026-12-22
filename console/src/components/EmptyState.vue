<script setup lang="ts">
// Nothing to show: say so, and what to do next (the slot).
defineProps<{ title: string }>()
</script>

<template>
  <div class="empty"><b>{{ title }}</b><slot /></div>
</template>
