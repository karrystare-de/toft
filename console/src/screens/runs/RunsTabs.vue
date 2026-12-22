<script setup lang="ts">
import { RouterLink } from 'vue-router'

defineProps<{ level: string; runs?: number | null; sessions?: number | null }>()
</script>

<template>
  <div class="tabs">
    <RouterLink :to="`/l/${encodeURIComponent(level)}/runs`">Runs <span class="count">{{ runs ?? '' }}</span></RouterLink>
    <RouterLink :to="`/l/${encodeURIComponent(level)}/sessions`">Open sessions <span class="count">{{ sessions ?? '' }}</span></RouterLink>
  </div>
</template>
