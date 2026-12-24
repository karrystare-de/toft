<script setup lang="ts">
// How a run ended, or that it goes on, as a dot: its name is read, and shows in a tip.
import { computed } from 'vue'
import { statusLabel } from '../status'
import { visible } from '../text'

const props = defineProps<{ status: string }>()
const known = computed(() => props.status.replace(/[^a-z_]/g, ''))
</script>

<template>
  <span class="dot" :class="`ran-${known}`" :title="visible(statusLabel(status))"><span class="hidden">{{ visible(statusLabel(status)) }}</span></span>
</template>
