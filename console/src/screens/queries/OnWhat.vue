<script setup lang="ts">
// The environment of the profile that a statement runs on, in words: production stands out by more
// than its colour.
import { computed } from 'vue'
import { visible } from '../../text'

const props = defineProps<{ lakes: boolean; environment: string | null; production?: boolean }>()
const said = computed(() => (props.lakes ? 'lake tables' : props.environment ? visible(props.environment) : 'no environment'))
</script>

<template><span class="pill on-what" :class="{ 'is-prod': production, 'is-other': environment && !production }">{{ said }}</span></template>
