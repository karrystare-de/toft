<script setup lang="ts">
// What went wrong and how to fix it, in the server's words; and in the slot, what only the page
// knows of it.
import type { Issue } from '../api'
import { visible } from '../text'
import SaidWords from './SaidWords.vue'

defineProps<{ issue: Issue }>()
</script>

<template>
  <div class="error" role="alert">
    <div class="error-said">
      <span class="code">{{ visible(issue.code) }}</span>
      <span><SaidWords :text="issue.message" /></span>
    </div>
    <div v-if="issue.hint" class="fix"><b>How to fix:</b> <SaidWords :text="issue.hint" /></div>
    <slot />
  </div>
</template>
