<script setup lang="ts">
// A text with what was looked for marked in it.
import type { Piece } from '../marks'
import { visible } from '../text'

defineProps<{ pieces: Piece[] }>()
</script>

<template>
  <template v-for="(piece, at) in pieces" :key="at"><mark v-if="piece.hit">{{ visible(piece.text) }}</mark><template v-else>{{ visible(piece.text) }}</template></template>
</template>
