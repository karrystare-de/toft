<script setup lang="ts">
// How the last lint or test went: a colour for the eye, and one word for every reader.
import StatusDot from '../../components/StatusDot.vue'
import type { Went } from './shapes'
import { wentOf } from './words'

defineProps<{ went: Went }>()
</script>

<template>
  <span class="project-went"><StatusDot :status="went.passed ? 'success' : 'failed'" said />{{ wentOf(went) }}</span>
</template>
