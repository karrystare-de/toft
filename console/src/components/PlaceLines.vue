<script setup lang="ts">
// Where a text says something: the sentence around each place, with what it says there marked.
import { number, visible } from '../text'

export interface Place { before: string; link: string; after: string }
defineProps<{ places: readonly Place[]; /** How many there are in all. */ times: number }>()
</script>

<template>
  <p v-for="(place, at) in places" :key="at" class="place">{{ visible(place.before) }}<mark>{{ visible(place.link) }}</mark>{{ visible(place.after) }}</p>
  <p v-if="times > places.length" class="muted small">and {{ number(times - places.length) }} more {{ times - places.length === 1 ? 'time' : 'times' }} in it</p>
</template>
