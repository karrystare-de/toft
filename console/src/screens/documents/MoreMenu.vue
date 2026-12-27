<script setup lang="ts">
// What is done less often with a document. The focus goes into it, and back to its button, but for
// Rename, whose form has it next.
import { nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { useKey } from '../../keys'
import { pageIn, withQuery } from '../../levels'
import MakeTask from '../inbox/MakeTask.vue'
import type { Document } from './shapes'

defineProps<{ level: string; document: Document; fixed: string | null; making: string | null }>()
const emit = defineEmits<{ rename: []; sections: []; copy: []; archive: []; trash: [] }>()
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
  if (open.value) await toggle()
  act()
}
function rename(): void {
  open.value = false
  emit('rename')
}
useKey(() => (open.value ? 'cancel' : undefined), toggle, { does: () => 'Close the menu' })
defineExpose({ focus: () => button.value?.focus() })
</script>

<template>
  <div class="menu-place">
    <KeyButton ref="button" act="menu" :aria-expanded="open" @press="toggle">More</KeyButton>
    <!-- there while it is closed too: what is in it has its keys then -->
    <div v-show="open" ref="menu" class="menu" role="group" aria-label="More actions">
      <KeyButton act="rename" :unavailable="fixed" @press="rename">Rename…</KeyButton>
      <KeyButton alike :unavailable="fixed" @press="pick(() => emit('sections'))">Add missing sections…</KeyButton>
      <KeyButton act="copyLink" @press="pick(() => emit('copy'))">Copy link</KeyButton>
      <MakeTask :level="level" :about="{ id: document.id, what: document.kind === 'design' ? 'design' : 'document', name: document.title }" :keyless="document.kind === 'design'" :before="() => pick(() => undefined)" />
      <RouterLink v-if="document.kind !== 'design'" :to="withQuery(pageIn(level, 'designs', 'new'), { from: document.id })">Make a design of it…</RouterLink>
      <RouterLink :to="pageIn(level, 'artifacts', document.id)">What touched it, its description</RouterLink>
      <hr>
      <KeyButton alike :unavailable="fixed ?? making" @press="pick(() => emit('archive'))">{{ document.status === 'archived' ? 'Unarchive' : 'Archive' }}</KeyButton>
      <KeyButton act="remove" look="danger" :unavailable="fixed ?? making" @press="pick(() => emit('trash'))">Move to trash</KeyButton>
    </div>
  </div>
</template>
