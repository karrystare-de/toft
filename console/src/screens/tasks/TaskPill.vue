<script setup lang="ts">
// A task's status.
import { lower, type Status } from './tasks'

defineProps<{ status: Status }>()
</script>

<template><span class="pill" :class="`task-${status}`">{{ lower(status) }}</span></template>
