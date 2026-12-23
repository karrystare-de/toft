<script setup lang="ts">
// Text of more than one line: Ctrl+Enter keeps it, Esc leaves things as they are.
import { onMounted, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'

const props = defineProps<{ text: string; maxlength?: number }>()
const emit = defineEmits<{ save: [text: string]; cancel: [] }>()
useOwnKeys()
const draft = ref(props.text)
const box = useTemplateRef('box')
onMounted(() => box.value?.focus())
</script>

<template>
  <div class="stack">
    <textarea ref="box" v-model="draft" aria-label="Description" rows="4" :maxlength="maxlength ?? 2000" autocomplete="one-time-code" form="nowhere" />
    <div class="row end">
      <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton keys="Ctrl+Enter" look="main" @press="emit('save', draft)">Save</KeyButton>
    </div>
  </div>
</template>
