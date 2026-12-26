<script setup lang="ts">
// What was read at the end of a line, each with the press that puts it back into the title.
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { visible } from '../../text'
import { type Read, saidOfRead } from './tasks'

defineProps<{ read: readonly Read[]; today: string }>()
const emit = defineEmits<{ back: [read: Read] }>()
</script>

<template>
  <KeyButton v-for="one in read" :key="one.words" alike small look="chip" :class="['read-chip', { 'is-high': one.what === 'priority' && one.value === 'high', 'is-tag': one.what === 'tag' }]" @press="emit('back', one)">
    <span class="chip-name">{{ visible(saidOfRead(one, today)) }}</span><ShapeIcon shape="putBack" /><span class="hidden">: put it back into the title</span>
  </KeyButton>
</template>
