<script setup lang="ts">
// Something to fill in, over the page: it takes the keyboard, Esc leaves things as they are, and
// what opened it gets the focus back. Its buttons are its content's own.
import { onBeforeUnmount, onMounted, useTemplateRef } from 'vue'
import { openedBy, useOwnKeys } from '../keys'
import { closeBox, openOver } from '../modal'

defineProps<{ title: string }>()
const emit = defineEmits<{ cancel: [] }>()
useOwnKeys(true)
const box = useTemplateRef('box')
const before = openedBy()
onMounted(() => {
  openOver(box.value)
  const find = (what: string) => box.value?.querySelector<HTMLElement>(what)
  ;(find('.dropped :is(input, textarea, select)') ?? find('input, textarea, select') ?? box.value)?.focus()
})
onBeforeUnmount(() => {
  closeBox(box.value)
  if (before?.isConnected) before.focus()
})
</script>

<template>
  <dialog ref="box" class="form-box" :aria-label="title" tabindex="-1" @cancel.prevent="emit('cancel')">
    <h2>{{ title }}</h2>
    <slot />
  </dialog>
</template>
