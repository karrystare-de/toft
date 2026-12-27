<script setup lang="ts">
// A level's name beside its colour, and the way to it.
import { RouterLink } from 'vue-router'
import LevelSquare from '../../components/LevelSquare.vue'
import { screenIn } from '../../goto'
import { labelOf, levelNamed } from '../../levels'
import { FIRST } from '../../screens'
import { visible } from '../../text'

defineProps<{ of: string; plain?: boolean }>()
</script>

<template>
  <span class="every-level">
    <LevelSquare :of="levelNamed(of)" plain />
    <template v-if="plain">{{ visible(labelOf(of)) }}</template>
    <RouterLink v-else :to="screenIn(of, FIRST)">{{ visible(labelOf(of)) }}</RouterLink>
  </span>
</template>
