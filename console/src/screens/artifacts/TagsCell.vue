<script setup lang="ts">
// The tags in a row of a list: three of them, and how many more there are. One that is nested breaks behind its `/`.
import { visible } from '../../text'

defineProps<{ tags: string[] }>()
const partsOf = (tag: string): string[] => visible(tag).split(/(?<=\/)/)
</script>

<template>
  <div class="row tight">
    <span v-for="tag in tags.slice(0, 3)" :key="tag" class="tag">#<template v-for="(part, nth) in partsOf(tag)" :key="nth">{{ part }}<wbr></template></span>
    <span v-if="tags.length > 3" class="muted small" :title="visible(tags.join(', '))">+{{ tags.length - 3 }}</span>
  </div>
</template>
