<script setup lang="ts">
// Asks before something that can't be undone: Esc keeps things as they are, Enter does it. In the
// page's flow, or over the page (`over`).
import { onBeforeUnmount, onMounted, useTemplateRef } from 'vue'
import { useOwnKeys } from '../keys'
import KeyButton from './KeyButton.vue'

const props = defineProps<{ title: string; keep: string; act: string; over?: boolean; danger?: boolean }>()
const emit = defineEmits<{ keep: []; act: [] }>()

useOwnKeys(props.over)
const box = useTemplateRef('box')
const before = document.activeElement // what opened it gets the focus back
onMounted(() => {
  if (props.over) box.value?.showModal()
  else box.value?.show()
  box.value?.focus()
})
onBeforeUnmount(() => {
  box.value?.close()
  if (before instanceof HTMLElement && before.isConnected) before.focus()
})
</script>

<template>
  <dialog
    ref="box" class="confirm" :class="{ over }" role="alertdialog" :aria-label="title" tabindex="-1"
    @cancel.prevent="emit('keep')"
  >
    <div class="confirm-said"><b>{{ title }}</b><slot /></div>
    <KeyButton keys="Escape" @press="emit('keep')">{{ keep }}</KeyButton>
    <KeyButton keys="Enter" :look="danger ? 'danger-main' : 'main'" @press="emit('act')">{{ act }}</KeyButton>
  </dialog>
</template>
