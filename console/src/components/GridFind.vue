<script setup lang="ts">
// The field over a grid's rows, or over a log, that finds in them. Its keys are its own: Enter goes on,
// Shift+Enter back, Esc leaves it.
import { onMounted, useTemplateRef } from 'vue'
import KeyButton from './KeyButton.vue'
import KeyHint from './KeyHint.vue'

const { label = 'Find in the rows that came', example = 'A word, or @ and a column’s name' } = defineProps<{ said: string; label?: string; example?: string }>()
const emit = defineEmits<{ step: [by: 1 | -1]; close: [] }>()
const text = defineModel<string>({ required: true })
const box = useTemplateRef('box')
function start(): void {
  box.value?.focus()
  box.value?.select()
}
onMounted(start)
/** Whether some of its own text is picked, which Ctrl+C copies then. */
const marked = () => box.value?.selectionStart !== box.value?.selectionEnd
defineExpose({ start, marked, has: (one: Element | null) => !!one && one === box.value })
</script>

<template>
  <div class="grid-find" role="search">
    <label class="field">
      <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11a7 7 0 1 0 14 0a7 7 0 1 0 -14 0M20 20l-3.5-3.5" /></svg>
      <input
        ref="box" v-model="text" type="text" :aria-label="label" :placeholder="example" maxlength="500" autocomplete="one-time-code" form="nowhere" spellcheck="false"
        @keydown.enter.exact.prevent="emit('step', 1)" @keydown.shift.enter.prevent="emit('step', -1)" @keydown.esc.stop.prevent="emit('close')"
      >
    </label>
    <span class="small grow" role="status">{{ said }}</span>
    <KeyButton alike small @press="emit('step', -1)">Previous <KeyHint keys="Shift+Enter" /></KeyButton>
    <KeyButton alike small @press="emit('step', 1)">Next <KeyHint keys="Enter" /></KeyButton>
    <KeyButton alike small @press="emit('close')">Close <KeyHint keys="Escape" /></KeyButton>
  </div>
</template>
