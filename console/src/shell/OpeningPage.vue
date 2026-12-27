<script setup lang="ts">
// `/`, on its way to the first screen; or an address with nothing at it. Without a level neither shows
// (`NoLevel.vue`).
import { computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import EmptyState from '../components/EmptyState.vue'
import { firstLevel, pageIn, start } from '../levels'
import { FIRST } from '../screens'

const props = defineProps<{ lost?: boolean }>()
const level = computed(() => start.value && firstLevel(start.value))
const first = computed(() => pageIn(level.value ?? '', FIRST.path))
if (!props.lost && level.value) void useRouter().replace(first.value)
</script>

<template>
  <section class="page">
    <EmptyState v-if="lost" title="Nothing is at this address">
      <RouterLink v-if="level" :to="first">{{ FIRST.label }}</RouterLink>
    </EmptyState>
  </section>
</template>
