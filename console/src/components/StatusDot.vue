<script setup lang="ts">
// How a run ended, or that it goes on, as a dot, the one round sign there is: its name is read, and
// shows in a tip. `said`: the words beside it say so.
import { computed } from 'vue'
import { statusLabel } from '../status'
import { visible } from '../text'

const props = defineProps<{ status: string; said?: boolean }>()
const known = computed(() => props.status.replace(/[^a-z_]/g, ''))
const label = computed(() => visible(statusLabel(props.status)))
</script>

<template>
  <span class="dot" :class="`ran-${known}`" :title="said ? undefined : label" :aria-hidden="said || undefined"><span v-if="!said" class="hidden">{{ label }}</span></span>
</template>
