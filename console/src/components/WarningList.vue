<script setup lang="ts">
import type { Issue } from '../api'
import { visible } from '../text'

defineProps<{ warnings: Issue[] }>()
</script>

<template>
  <ul v-if="warnings.length" class="warnings">
    <li v-for="(warning, at) in warnings" :key="at">
      <span class="code">{{ visible(warning.code) }}</span> {{ visible(warning.message) }}
      <template v-if="warning.hint"> {{ visible(warning.hint) }}</template>
    </li>
  </ul>
</template>
