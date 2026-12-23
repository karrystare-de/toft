<script setup lang="ts">
// Asks before something that can't be undone: Esc keeps things as they are, Enter does it. In the
// page's flow, or over the page (`over`). It takes no key for a moment, as the second of two quick
// ones was pressed before anybody read the question; and no Enter that is typed somewhere else. A
// question that comes after another one has a key of its own (`actKeys`): Enter twice answers one.
import { onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import { useOwnKeys } from '../keys'
import KeyButton from './KeyButton.vue'

const props = withDefaults(
  defineProps<{ title: string; keep: string; act: string; actKeys?: string; over?: boolean; danger?: boolean }>(),
  { actKeys: 'Enter' },
)
const emit = defineEmits<{ keep: []; act: [] }>()

const MOMENT = 500 // ms
const read = ref(false)
const reading = window.setTimeout(() => { read.value = true }, MOMENT)
useOwnKeys(props.over, () => read.value)
const box = useTemplateRef('box')
const inBox = () => !!box.value?.contains(document.activeElement)
const before = document.activeElement // what opened it gets the focus back
onMounted(() => {
  if (props.over) box.value?.showModal()
  else box.value?.show()
  box.value?.focus()
})
onBeforeUnmount(() => {
  clearTimeout(reading)
  const elsewhere = !inBox() && document.activeElement !== document.body
  box.value?.close()
  if (!elsewhere && before instanceof HTMLElement && before.isConnected) before.focus()
})
</script>

<template>
  <dialog
    ref="box" class="confirm" :class="{ over }" role="alertdialog" :aria-label="title" tabindex="-1"
    @cancel.prevent="emit('keep')"
  >
    <div class="confirm-said"><b>{{ title }}</b><slot /></div>
    <KeyButton keys="Escape" @press="emit('keep')">{{ keep }}</KeyButton>
    <KeyButton :keys="actKeys" :key-when="actKeys === 'Enter' ? inBox : undefined" :look="danger ? 'danger-main' : 'main'" @press="emit('act')">{{ act }}</KeyButton>
  </dialog>
</template>
