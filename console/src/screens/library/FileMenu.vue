<script setup lang="ts">
// What is done less often with a file. The focus goes into it, and back to its button.
import { nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { useKey } from '../../keys'
import { pageIn } from '../../levels'
import MakeTask from '../inbox/MakeTask.vue'
import { bareOf, type LibraryFile } from './shapes'

defineProps<{ level: string; file: LibraryFile; fixed: string | null; making: string | null }>()
const emit = defineEmits<{ link: []; archive: []; trash: [] }>()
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
useKey(() => (open.value ? 'cancel' : undefined), toggle, { does: () => 'Close the menu' })
defineExpose({ focus: () => button.value?.focus() })
</script>

<template>
  <div class="menu-place">
    <KeyButton ref="button" act="menu" :aria-expanded="open" @press="toggle">More</KeyButton>
    <!-- there while it is closed too: what is in it has its keys then -->
    <div v-show="open" ref="menu" class="menu of-file" role="group" aria-label="More actions">
      <KeyButton act="copyLink" @press="pick(() => emit('link'))">Copy the link to this page</KeyButton>
      <MakeTask :level="level" :about="{ id: file.id, what: 'file', name: bareOf(file.title ?? file.id) }" keyless :before="() => pick(() => undefined)" />
      <RouterLink :to="pageIn(level, 'artifacts', file.id)">Its artifact page: what touched it, supersede</RouterLink>
      <hr>
      <KeyButton alike :unavailable="fixed ?? making ?? (file.status === 'superseded' ? 'It is superseded: its artifact page takes that back' : null)" @press="pick(() => emit('archive'))">{{ file.status === 'archived' ? 'Unarchive' : 'Archive' }}</KeyButton>
      <KeyButton act="remove" look="danger" :unavailable="fixed ?? making" @press="pick(() => emit('trash'))">Move to the trash</KeyButton>
    </div>
  </div>
</template>
