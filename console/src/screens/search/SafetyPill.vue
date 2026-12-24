<script setup lang="ts">
// What an operation does to what is there, after its safety tier.
import { computed } from 'vue'
import { visible } from '../../text'
import { type Does, safetyOf } from './form'

const props = defineProps<{ of: Does }>()
const LOOK = { '': 'is-quiet', changes: 'is-partial', twice: 'is-failed' }
const safety = computed(() => safetyOf(props.of))
</script>

<template><span class="pill" :class="LOOK[safety.mark]">{{ of.tier }} · {{ visible(safety.said) }}</span></template>
