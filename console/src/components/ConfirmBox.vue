<script setup lang="ts">
// Asks before something that can't be undone: Esc keeps things as they are, Enter does it. In the
// page's flow, or over the page (`over`). It takes no key for a moment, nor a click on its yes
// (`moment.ts`); and no Enter that is typed somewhere else. A question that comes after another one,
// or whose yes nothing takes back, has a key of its own (`by="yes"`): Enter twice answers one. `cannot`
// says why there is nothing to say yes to, for a question in which something is picked.
import { onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import { giveBack } from '../focus'
import { openedBy, useOwnKeys } from '../keys'
import { closeBox, openOver } from '../modal'
import { MOMENT, useMoment } from '../moment'
import { rowKept } from '../rows'
import KeyButton from './KeyButton.vue'

const props = withDefaults(
  defineProps<{ title: string; keep: string; does: string; by?: 'confirm' | 'yes'; cannot?: string | null; over?: boolean; danger?: boolean }>(),
  { by: 'confirm' },
)
const emit = defineEmits<{ keep: []; act: [] }>()

const read = ref(false)
const reading = window.setTimeout(() => { read.value = true }, MOMENT)
useOwnKeys(props.over, () => read.value)
useMoment(() => [props.title, props.does])
const box = useTemplateRef('box')
const inBox = () => !!box.value?.contains(document.activeElement)
const before = openedBy() // it gets the focus back, or the row next to one that is gone
const toRow = rowKept(before)
onMounted(() => {
  if (props.over) openOver(box.value)
  else box.value?.show()
  box.value?.focus()
})
onBeforeUnmount(() => {
  clearTimeout(reading)
  const elsewhere = !inBox() && document.activeElement !== document.body
  closeBox(box.value)
  if (elsewhere) return
  giveBack(before, toRow)
  if (!props.over) before?.scrollIntoView?.({ block: 'nearest' }) // the page had scrolled to the question
})
</script>

<template>
  <dialog
    ref="box" class="confirm" :class="{ over }" role="alertdialog" :aria-label="title" tabindex="-1"
    @cancel.self.prevent="emit('keep')"
  >
    <div class="confirm-said"><b>{{ title }}</b><slot /></div>
    <KeyButton act="cancel" @press="emit('keep')">{{ keep }}</KeyButton>
    <KeyButton :act="by" :key-when="by === 'confirm' ? inBox : undefined" :look="danger ? 'danger-main' : 'main'" :unavailable="cannot" @press="emit('act')">{{ does }}</KeyButton>
  </dialog>
</template>
