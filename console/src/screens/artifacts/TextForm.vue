<script setup lang="ts">
// Text of more than one line: Ctrl+Enter keeps it, Esc leaves things as they are.
import { onMounted, ref, useTemplateRef, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'

const props = defineProps<{ text: string; maxlength?: number; label?: string }>()
const emit = defineEmits<{ typed: [text: string]; save: [text: string]; cancel: [] }>()
useOwnKeys()
const draft = ref(props.text)
watch(draft, (text) => emit('typed', text))
const box = useTemplateRef('box')
onMounted(() => box.value?.focus())
</script>

<template>
  <div class="stack">
    <textarea ref="box" v-model="draft" :aria-label="label ?? 'Description'" rows="4" :maxlength="maxlength ?? 2000" autocomplete="one-time-code" form="nowhere" />
    <div class="row end">
      <span class="muted small grow"><slot /></span>
      <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton keys="Ctrl+Enter" look="main" @press="emit('save', draft)">Save</KeyButton>
    </div>
  </div>
</template>
