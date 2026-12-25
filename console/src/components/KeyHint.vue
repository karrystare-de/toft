<script setup lang="ts">
// The keys that do something, as the keyboard shows them.
import { shownKeys } from '../keys'

/** `said`: read out too, where no button beside it says its key. */
defineProps<{ keys: string; said?: boolean }>()
</script>

<template>
  <span class="keys" :aria-hidden="said ? undefined : 'true'"><kbd v-for="key in shownKeys(keys)" :key="key">{{ key }}</kbd></span>
</template>
