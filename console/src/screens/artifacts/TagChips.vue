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
      <KeyButton v-if="tags.more.value > 0" alike small :on="tags.whole.value" @press="tags.turn">{{ tags.whole.value ? 'Fewer tags' : `${tags.more.value.toLocaleString('en')} more` }}<span v-if="!tags.whole.value" class="hidden"> tags</span></KeyButton>
    </div>
  </div>
</template>
