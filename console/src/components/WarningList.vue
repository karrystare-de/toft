<script setup lang="ts">
import type { Issue } from '../api'
import { visible } from '../text'
import SaidWords from './SaidWords.vue'

defineProps<{ warnings: Issue[] }>()
</script>

<template>
  <ul v-if="warnings.length" class="warnings">
    <li v-for="(warning, at) in warnings" :key="at">
      <span class="code">{{ visible(warning.code) }}</span> <SaidWords :text="warning.message" />{{ ' ' }}
      <div v-if="warning.hint" class="fix"><b>How to fix:</b> <SaidWords :text="warning.hint" /></div>
    </li>
  </ul>
</template>
