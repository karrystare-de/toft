<script setup lang="ts">
// The keys that do something, as the keyboard shows them.
import { shownKeys } from '../keys'

defineProps<{ keys: string }>()
</script>

<template>
  <span class="keys" aria-hidden="true"><kbd v-for="key in shownKeys(keys)" :key="key">{{ key }}</kbd></span>
</template>
