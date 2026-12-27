<script setup lang="ts">
// Whether what was typed is kept, as a line: its sign, and one sentence, whose moments stand and are
// copied within it.
import SavedSign, { type Look } from './SavedSign.vue'
import TimedWords from './TimedWords.vue'

defineProps<{ look: Look; text: string }>()
</script>

<template>
  <span class="save-line muted small"><SavedSign :look="look" /><span><TimedWords :text="text" /></span></span>
</template>
