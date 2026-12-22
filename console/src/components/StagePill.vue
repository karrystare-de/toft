<script setup lang="ts">
// The stage of an artifact, in the colour its stage has.
import { computed } from 'vue'
import { visible } from '../text'

const props = defineProps<{ stage: string }>()
const known = computed(() => props.stage.replace(/[^a-z_]/g, ''))
</script>

<template><span class="pill" :class="`stage-${known}`">{{ visible(stage) }}</span></template>
