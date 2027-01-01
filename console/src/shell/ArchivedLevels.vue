<script setup lang="ts">
// The archived tenants, under one button of the level switcher. Each keeps its number, and so its key,
// which works while none of them shows.
import { ref, useTemplateRef } from 'vue'
import { LEVELS } from '../acts'
import KeyButton from '../components/KeyButton.vue'
import PopList from '../components/PopList.vue'
import { useKey } from '../keys'
import type { Level } from '../levels'
import { visible } from '../text'
import ArchivedSince from './ArchivedSince.vue'
import LevelButton from './LevelButton.vue'

const props = defineProps<{ levels: Level[]; current: string | null }>()
const emit = defineEmits<{ go: [level: string] }>()
const open = ref(false)
const button = useTemplateRef('button')
function close(back: boolean): void {
  open.value = false
  if (back) button.value?.focus()
}
function go(level: string): void {
  if (open.value) close(true)
  emit('go', level)
}
for (const act of LEVELS.slice(1)) { // the first is personal's, which is never archived
  // the one that is open is in the row, and its button there has the key
  const its = () => props.levels.find(({ name, number }) => LEVELS[number - 1] === act && name !== props.current)?.name
  useKey(() => (its() ? act : undefined), () => { const to = its(); if (to) go(to) }, { does: () => `Open ${visible(its() ?? '')}` })
}
</script>

<template>
  <div class="pop">
    <KeyButton ref="button" alike look="segment" :aria-expanded="open" @press="open = !open">More <span class="count">{{ levels.length }}</span></KeyButton>
    <PopList v-if="open" name="Archived tenants" @close="close">
      <div class="pop-name">Archived</div>
      <LevelButton v-for="one in levels" :key="one.name" :of="one" :current="one.name === current" @go="go"><ArchivedSince :of="one" /></LevelButton>
      <p class="pop-note">Each keeps its number: Alt and the number opens it, and Ctrl+K finds it.</p>
    </PopList>
  </div>
</template>
