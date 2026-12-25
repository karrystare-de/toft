<script setup lang="ts">
// How old the sizes on a page are: they are counted once, and again when the reader asks. A screen
// reader hears when the counting starts and when it is done, not each number between.
import { ref, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { ago, wholeMoment } from '../../time'

const props = defineProps<{ left: number; at: string | null }>()
const emit = defineEmits<{ again: [] }>()
const said = ref('')
watch(() => props.left > 0, (counting, before) => {
  said.value = counting ? 'Sizes are being counted.' : before ? 'The sizes are counted.' : ''
}, { immediate: true })
</script>

<template>
  <div class="row">
    <span v-if="left" class="muted small">{{ left }} size{{ left === 1 ? ' is' : 's are' }} being counted.</span>
    <span v-else-if="at" class="muted small" :title="wholeMoment(at)">Counted {{ ago(at) }}.</span>
    <KeyButton act="countAgain" small :unavailable="left ? 'They are being counted' : null" @press="emit('again')">Count again</KeyButton>
    <span class="hidden" role="status">{{ said }}</span>
  </div>
</template>
