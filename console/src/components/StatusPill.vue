<script setup lang="ts">
import { computed } from 'vue'
import { statusLabel } from '../status'
import { visible } from '../text'

const props = defineProps<{ status: string }>()
const known = computed(() => props.status.replace(/[^a-z_]/g, ''))
</script>

<template>
  <span class="pill" :class="`is-${known}`">{{ visible(statusLabel(status)) }}</span>
</template>
