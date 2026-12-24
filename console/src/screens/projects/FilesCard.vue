<script setup lang="ts">
// The project's files, a folder at a time, read-only.
import { shallowRef } from 'vue'
import { useKept } from '../../visits'
import FolderRows from './FolderRows.vue'

defineProps<{ level: string; scope: string; fresh: number }>()
/** The folders that are open, by their paths. */
const open = shallowRef<string[]>([])
useKept('open folders', open)
</script>

<template>
  <section class="card" aria-label="Files">
    <div class="row"><h2>Files</h2><span class="muted small">read-only here; edit in VS Code</span></div>
    <FolderRows v-model:open="open" :level="level" :scope="scope" dir="" :fresh="fresh" />
  </section>
</template>
