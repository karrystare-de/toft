<script setup lang="ts">
// The way into focus mode, in the head of a page that has a text, and out of it (`focusmode.ts`).
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { focusing, useFocusMode } from '../../focusmode'

const props = defineProps<{
  /** The box of its text, once it is there. */
  text: () => { focus: () => void; staysPut: (change: () => Promise<void>) => Promise<void> } | null
}>()
const turn = useFocusMode(async (change) => (props.text()?.staysPut ?? ((does) => does()))(change), () => props.text()?.focus())
</script>

<template>
  <KeyButton v-if="focusing" act="focusMode" look="main" @press="turn">Leave focus mode</KeyButton>
  <KeyButton v-else act="focusMode" look="icon" label="Focus mode" @press="turn"><ShapeIcon shape="focus" /></KeyButton>
</template>
