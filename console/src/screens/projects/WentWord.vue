<script setup lang="ts">
// How the last lint or test went: a colour for the eye, and one word for every reader.
import type { Went } from './shapes'
import { wentOf } from './words'

defineProps<{ went: Went }>()
</script>

<template>
  <span class="project-went"><span class="dot" :class="went.passed ? 'ran-success' : 'ran-failed'" aria-hidden="true" />{{ wentOf(went) }}</span>
</template>
