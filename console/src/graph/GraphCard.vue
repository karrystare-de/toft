<script setup lang="ts">
// The graph as a card of an artifact's page.
import NeighboursGraph from './NeighboursGraph.vue'

defineProps<{ level: string; id: string; name: string; links: readonly object[] | null }>()
</script>

<template>
  <section class="card" aria-label="Graph">
    <h2>Graph</h2>
    <NeighboursGraph :id="id" :level="level" :name="name" :links="links" />
  </section>
</template>
