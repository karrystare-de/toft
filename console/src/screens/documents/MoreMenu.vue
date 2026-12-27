<script setup lang="ts">
// What is done less often with a document. The focus goes into it, and back to its button, but for
// Rename, whose form has it next.
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import type { Todo } from '../../editor/ticks'
import { useKey } from '../../keys'
import { pageIn, withQuery } from '../../levels'
import MakeTask from '../inbox/MakeTask.vue'
import type { Document } from './shapes'

const props = defineProps<{
  level: string
  document: Document
  fixed: string | null
  making: string | null
  /** The line of a checklist that the cursor of the text is in. */
  todo: () => Todo | null
}>()
const emit = defineEmits<{ rename: []; sections: []; task: [todo: Todo]; print: []; copy: []; archive: []; trash: [] }>()
const open = ref(false)
/** What it was as the menu opened: the text has the cursor still, but not the focus. */
const line = shallowRef<Todo | null>(null)
const button = useTemplateRef('button')
const menu = useTemplateRef('menu')
async function toggle(): Promise<void> {
  open.value = !open.value
  if (open.value) line.value = props.todo()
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
    <div v-show="open" ref="menu" class="menu of-document" role="group" aria-label="More actions">
      <KeyButton act="rename" :unavailable="fixed" @press="rename">Rename…</KeyButton>
      <KeyButton alike :unavailable="fixed" @press="pick(() => emit('sections'))">Add missing sections…</KeyButton>
      <KeyButton act="copyLink" @press="pick(() => emit('copy'))">Copy link</KeyButton>
      <KeyButton alike @press="pick(() => emit('print'))">Print or save as PDF</KeyButton>
      <MakeTask :level="level" :about="{ id: document.id, what: document.kind === 'design' ? 'design' : 'document', name: document.title }" :keyless="document.kind === 'design'" :before="() => pick(() => undefined)" />
      <KeyButton alike :unavailable="fixed ?? making ?? (line ? null : 'The cursor is in no open line of a checklist')" @press="pick(() => { if (line) emit('task', line) })">Make a task of the line <KeyHint keys="Ctrl+Shift+." /></KeyButton>
      <RouterLink v-if="document.kind !== 'design'" :to="withQuery(pageIn(level, 'designs', 'new'), { from: document.id })">Make a design of it…</RouterLink>
      <RouterLink :to="pageIn(level, 'artifacts', document.id)">What touched it, its description</RouterLink>
      <hr>
      <KeyButton alike :unavailable="fixed ?? making" @press="pick(() => emit('archive'))">{{ document.status === 'archived' ? 'Unarchive' : 'Archive' }}</KeyButton>
      <KeyButton act="remove" look="danger" :unavailable="fixed ?? making" @press="pick(() => emit('trash'))">Move to trash</KeyButton>
    </div>
  </div>
</template>
