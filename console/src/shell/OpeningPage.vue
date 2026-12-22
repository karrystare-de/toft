<script setup lang="ts">
// `/`, on its way to the first screen; or an address with nothing at it.
import { computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import EmptyState from '../components/EmptyState.vue'
import TypedCommand from '../components/TypedCommand.vue'
import { firstLevel, start } from '../levels'
import { FIRST } from '../screens'

const props = defineProps<{ lost?: boolean }>()
const level = computed(() => start.value && firstLevel(start.value))
const first = computed(() => `/l/${encodeURIComponent(level.value ?? '')}/${FIRST.path}`)
if (!props.lost && level.value) void useRouter().replace(first.value)
</script>

<template>
  <section class="page">
    <EmptyState v-if="lost" title="Nothing is at this address">
      <RouterLink v-if="level" :to="first">{{ FIRST.label }}</RouterLink>
    </EmptyState>
    <EmptyState v-else-if="!level" title="There is no level to open">
      <span>Make a tenant with <TypedCommand command="tenant create NAME" />, then reload this page.</span>
    </EmptyState>
  </section>
</template>
