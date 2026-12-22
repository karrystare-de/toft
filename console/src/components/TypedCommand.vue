<script setup lang="ts">
// A toft command as the owner types it where the console was started: a run script takes the
// folder it is run in as toft's home, and `toft` alone would work in another.
import { computed } from 'vue'
import { start } from '../levels'
import { visible } from '../text'

defineProps<{ command: string }>()
const toft = computed(() => start.value?.toft ?? 'toft')
</script>

<template>
  <code>{{ visible(`${toft} ${command}`) }}</code><template v-if="toft !== 'toft'"> in the folder you started the console in</template>
</template>
