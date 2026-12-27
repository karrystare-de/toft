<script setup lang="ts">
// An error's words, with those in backticks drawn as code. The backticks stay in the text, unseen, so
// what is copied is what the server said. It is only ever text, never read as HTML or Markdown.
import { computed } from 'vue'
import { visible } from '../text'
import TimedWords from './TimedWords.vue'

const props = defineProps<{ text: string }>()
/** What is between a pair of backticks on one line, with no space beside them, at each odd place. */
const pieces = computed(() => visible(props.text).split(/`([^`\s](?:[^`\n]*[^`\s])?)`/))
</script>

<template>
  <template v-for="(piece, at) in pieces" :key="at"><code v-if="at % 2" class="said"><span class="tick">`</span>{{ piece }}<span class="tick">`</span></code><TimedWords v-else :text="piece" /></template>
</template>
