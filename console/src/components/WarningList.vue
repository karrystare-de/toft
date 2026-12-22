<script setup lang="ts">
import type { Issue } from '../api'
import { visible } from '../text'

defineProps<{ warnings: Issue[] }>()
</script>

<template>
  <ul v-if="warnings.length" class="warnings">
    <li v-for="(warning, at) in warnings" :key="at">
      <span class="code">{{ visible(warning.code) }}</span> {{ visible(warning.message) }}
      <div v-if="warning.hint" class="fix"><b>How to fix:</b> {{ visible(warning.hint) }}</div>
    </li>
  </ul>
</template>
