<script setup lang="ts">
// The names a field offers, for its `list`. What is picked goes into the field as it is, so it
// names the right thing; one that hides something is read beside it as what it is.
import { visible } from '../text'

defineProps<{ id: string; names: readonly string[] }>()
const safe = (name: string) => (visible(name) === name ? undefined : visible(name))
</script>

<template>
  <datalist :id="id"><option v-for="name in names" :key="name" :value="name" :label="safe(name)" /></datalist>
</template>
