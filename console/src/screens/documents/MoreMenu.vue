<script setup lang="ts">
// What is done less often with a document. The focus goes into it, and back to its button, but for
// Rename, whose form has it next.
import { nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import { useKey } from '../../keys'
import { pageIn, withQuery } from '../../levels'
import type { Document } from './shapes'

defineProps<{ level: string; document: Document; fixed: string | null; making: string | null }>()
const emit = defineEmits<{ rename: []; copy: []; archive: []; trash: [] }>()
const open = ref(false)
const button = useTemplateRef('button')
const menu = useTemplateRef('menu')
async function toggle(): Promise<void> {
  open.value = !open.value
  await nextTick()
  if (open.value) menu.value?.querySelector<HTMLElement>('button, a')?.focus()
  else button.value?.focus()
}
async function pick(act: () => void): Promise<void> {
  await toggle()
  act()
}
function rename(): void {
  open.value = false
  emit('rename')
}
useKey(() => (open.value ? 'Escape' : undefined), toggle)
defineExpose({ focus: () => button.value?.focus() })
</script>

<template>
  <div class="menu-place">
    <KeyButton ref="button" keys="Alt+M" :aria-expanded="open" @press="toggle">More</KeyButton>
    <OwnKeys v-if="open">
      <div ref="menu" class="menu" role="group" aria-label="More actions">
        <KeyButton keys="Alt+R" :unavailable="fixed" @press="rename">Rename…</KeyButton>
        <KeyButton keys="Alt+C" @press="pick(() => emit('copy'))">Copy link</KeyButton>
        <RouterLink v-if="document.kind !== 'design'" :to="withQuery(pageIn(level, 'designs', 'new'), { from: document.id })">Make a design of it…</RouterLink>
        <RouterLink :to="pageIn(level, 'artifacts', document.id)">What touched it, its description</RouterLink>
        <hr>
        <KeyButton keys="E" :unavailable="fixed ?? making" @press="pick(() => emit('archive'))">{{ document.status === 'archived' ? 'Unarchive' : 'Archive' }}</KeyButton>
        <KeyButton keys="Alt+X" look="danger" :unavailable="fixed ?? making" @press="pick(() => emit('trash'))">Move to trash</KeyButton>
      </div>
    </OwnKeys>
  </div>
</template>
