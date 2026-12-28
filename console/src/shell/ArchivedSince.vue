<script setup lang="ts">
import TimeOf from '../components/TimeOf.vue'
import type { Level } from '../levels'
import { visible } from '../text'

defineProps<{ of: Level }>()
</script>

<template>
  <span class="muted"><template v-if="visible(of.status) === 'archived'">since <TimeOf :at="of.archived_at" /></template><template v-else>{{ visible(of.status) }}</template></span>
</template>
