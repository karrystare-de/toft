<script setup lang="ts">
// Something to fill in, over the page: it takes the keyboard, Esc leaves things as they are, and
// what opened it gets the focus back, or the row next to one that is gone. Its buttons are its
// content's own. A file input in it says `cancel` too, once its picker is closed with nothing picked: only its
// own closes a dialog. One that is complete as it opens takes no yes for a moment (`moment.ts`), until
// something is typed in it.
import { onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import { giveBack } from '../focus'
import { openedBy, useOwnKeys } from '../keys'
import { closeBox, openOver } from '../modal'
import { useMoment } from '../moment'
import { rowKept } from '../rows'

defineProps<{ title: string }>()
const emit = defineEmits<{ cancel: [] }>()
useOwnKeys(true)
const typed = ref(false)
useMoment(() => undefined, () => typed.value)
const box = useTemplateRef('box')
const before = openedBy()
const toRow = rowKept(before)
onMounted(() => {
  openOver(box.value)
  // the browser's own: Vue passes over what comes in the tick that a listener of its was made in
  for (const kind of ['input', 'change']) box.value?.addEventListener(kind, () => { typed.value = true })
  const find = (what: string) => box.value?.querySelector<HTMLElement>(what)
  ;(find('.dropped :is(input, textarea, select)') ?? find('input, textarea, select') ?? box.value)?.focus()
})
onBeforeUnmount(() => {
  closeBox(box.value)
  giveBack(before, toRow)
})
</script>

<template>
  <dialog ref="box" class="form-box" :aria-label="title" tabindex="-1" @cancel.self.prevent="emit('cancel')">
    <h2><slot name="title">{{ title }}</slot></h2>
    <slot />
  </dialog>
</template>
