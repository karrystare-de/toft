<script setup lang="ts">
// What started a run or opened a session: a notebook or script by its file's name, its whole
// path in the tip.
import { fileName, visible } from '../../text'
import { openedBy } from './filters'

defineProps<{ of: { notebook?: string | null; opened_by?: string | null } }>()
</script>

<template>
  <span v-if="of.notebook" :title="visible(of.notebook)">{{ visible(fileName(of.notebook)) }}</span>
  <template v-else>{{ visible(openedBy(of.opened_by)) }}</template>
</template>
