<script setup lang="ts">
// Whether a table's rows can be trusted, in a few words.
import { labelOf, lookOf, type Trust } from './trust'

defineProps<{ trust: Trust }>()
</script>

<template><span class="pill" :class="lookOf(trust)">{{ labelOf(trust) }}</span></template>
