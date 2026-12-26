<script setup lang="ts">
// The words of a line of the log, with what it links to: a task, a document, a run.
import { RouterLink } from 'vue-router'
import { visible } from '../../text'
import { hasPage, openIn, type Opened } from '../artifacts/address'
import type { Said } from './shapes'

defineProps<{ level: string; says: Said[]; more: boolean }>()
/** What a link opens; none for what is gone, or has no page. */
const opens = ({ to }: Said): Opened | null => (to && to.type && hasPage(to as Opened) ? to as Opened : null)
</script>

<template>
  <template v-for="(piece, at) in says" :key="at"><RouterLink v-if="opens(piece)" :to="openIn(level, opens(piece)!)">{{ visible(piece.text) }}</RouterLink><template v-else>{{ visible(piece.text) }}</template></template><span v-if="more" class="muted">… it says more</span>
</template>
