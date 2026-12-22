<script setup lang="ts">
// What went wrong and how to fix it, in the server's words.
import type { Issue } from '../api'
import { visible } from '../text'
import KeyButton from './KeyButton.vue'

defineProps<{ issue: Issue; retry?: boolean }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <div class="error" role="alert">
    <div class="error-said">
      <span class="code">{{ visible(issue.code) }}</span>
      <span>{{ visible(issue.message) }}</span>
    </div>
    <div v-if="issue.hint" class="fix"><b>How to fix:</b> {{ visible(issue.hint) }}</div>
    <KeyButton v-if="retry" keys="Alt+T" @press="$emit('retry')">Try again</KeyButton>
  </div>
</template>
