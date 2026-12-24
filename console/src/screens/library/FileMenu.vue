<script setup lang="ts">
// What is done less often with a file. The focus goes into it, and back to its button.
import { nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import { useKey } from '../../keys'
import { pageIn } from '../../levels'
import type { LibraryFile } from './shapes'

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
  await toggle()
  act()
}
useKey(() => (open.value ? 'Escape' : undefined), toggle)
defineExpose({ focus: () => button.value?.focus() })
</script>

<template>
  <div class="menu-place">
    <KeyButton ref="button" keys="Alt+M" :aria-expanded="open" @press="toggle">More</KeyButton>
    <OwnKeys v-if="open">
      <div ref="menu" class="menu of-file" role="group" aria-label="More actions">
        <KeyButton keys="Alt+K" @press="pick(() => emit('link'))">Copy the link to this page</KeyButton>
        <RouterLink :to="pageIn(level, 'artifacts', file.id)">Its artifact page: what touched it, supersede</RouterLink>
        <hr>
        <KeyButton keys="E" :unavailable="fixed ?? making ?? (file.status === 'superseded' ? 'It is superseded: its artifact page takes that back' : null)" @press="pick(() => emit('archive'))">{{ file.status === 'archived' ? 'Unarchive' : 'Archive' }}</KeyButton>
        <KeyButton keys="Alt+X" look="danger" :unavailable="fixed ?? making" @press="pick(() => emit('trash'))">Move to the trash</KeyButton>
      </div>
    </OwnKeys>
  </div>
</template>
