<script setup lang="ts">
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import type { useTags } from './tags'

defineProps<{ tags: ReturnType<typeof useTags> }>()
</script>

<template>
  <div v-if="tags.chips.value.length">
    <div class="choices-name">Tags</div>
    <div class="row tight">
      <KeyButton v-for="tag in tags.chips.value" :key="tag" alike look="chip" small :on="tags.on.value.includes(tag)" @press="tags.toggle(tag)">#{{ visible(tag) }}</KeyButton>
    </div>
  </div>
</template>
