<script setup lang="ts">
// How old the sizes on a page are: they are counted once, and again when the reader asks.
import KeyButton from '../../components/KeyButton.vue'
import { ago, wholeMoment } from '../../time'

defineProps<{ left: number; at: string | null }>()
const emit = defineEmits<{ again: [] }>()
</script>

<template>
  <div class="row">
    <span v-if="left" class="muted small" role="status">{{ left }} size{{ left === 1 ? ' is' : 's are' }} being counted; the others show already.</span>
    <span v-else-if="at" class="muted small" :title="wholeMoment(at)">Sizes counted {{ ago(at) }}.</span>
    <KeyButton keys="Alt+S" small :unavailable="left ? 'They are being counted' : null" @press="emit('again')">Count sizes again</KeyButton>
  </div>
</template>
