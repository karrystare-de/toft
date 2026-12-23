<script setup lang="ts">
// What an operation does to what is there, by its safety tier.
import { computed } from 'vue'
import { safetyOf, type Tool } from './tools'

const props = defineProps<{ of: Pick<Tool, 'tier' | 'asks'> }>()
const LOOK = { '': 'is-quiet', changes: 'is-partial', twice: 'is-failed' }
const safety = computed(() => safetyOf(props.of))
</script>

<template><span class="pill" :class="LOOK[safety.mark]">{{ of.tier }} · {{ safety.said }}</span></template>
