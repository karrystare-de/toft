<script setup lang="ts">
// What is done less often with a project. The focus goes into it, and back to its button.
import { nextTick, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import { useKey } from '../../keys'
import type { More } from './acts'

const props = defineProps<{ entries: readonly More[]; why: (entry: More) => string | null }>()
const emit = defineEmits<{ pick: [entry: More] }>()
const open = ref(false)
const button = useTemplateRef('button')
const menu = useTemplateRef('menu')
async function toggle(): Promise<void> {
  open.value = !open.value
  await nextTick()
  if (open.value) menu.value?.querySelector<HTMLElement>('button')?.focus()
  else button.value?.focus()
}
async function pick(entry: More): Promise<void> {
  await toggle() // a form that it opens gives the focus back to the menu's button
  emit('pick', entry)
}
useKey(() => (open.value ? 'cancel' : undefined), toggle, { does: () => 'Close the menu' })
const cannot = (entry: More) => props.why(entry)
</script>

<template>
  <div class="menu-place">
    <KeyButton ref="button" act="menu" :aria-expanded="open" @press="toggle">More</KeyButton>
    <OwnKeys v-if="open">
      <div ref="menu" class="menu" role="group" aria-label="More for this project">
        <KeyButton v-for="entry in entries" :key="entry.label" :act="entry.act" :unavailable="cannot(entry)" @press="pick(entry)">{{ entry.label }}</KeyButton>
      </div>
    </OwnKeys>
  </div>
</template>
