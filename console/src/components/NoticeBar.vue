<script setup lang="ts">
// The notice of the last change, with Undo when it can be undone (`changed` in notices.ts).
import { nextTick, useTemplateRef, watch } from 'vue'
import { focusIfLost } from '../focus'
import { hide, notice, undoNow } from '../notices'
import { visible } from '../text'
import KeyButton from './KeyButton.vue'
import WarningList from './WarningList.vue'

// a notice goes with the button that was pressed in it: the focus is then where it was before
const box = useTemplateRef('box')
let before: HTMLElement | null = null
function entered({ relatedTarget }: FocusEvent): void {
  if (!(relatedTarget instanceof Node && box.value?.contains(relatedTarget))) before = relatedTarget as HTMLElement | null
}
watch(notice, async () => {
  if (!box.value?.contains(document.activeElement)) return
  await nextTick()
  focusIfLost(before?.isConnected ? before : document.querySelector<HTMLElement>('#main'))
})
</script>

<template>
  <div ref="box" class="notice-place" @focusin="entered">
    <div v-if="notice" class="notice" :class="{ failed: notice.failed }" :role="notice.failed ? 'alert' : 'status'">
      <span class="notice-said">
        {{ visible(notice.text) }}
        <span v-if="notice.hint" class="notice-hint">{{ visible(notice.hint) }}</span>
        <WarningList :warnings="notice.warnings ?? []" />
      </span>
      <KeyButton v-if="notice.undo" keys="Alt+Z" look="link" @press="undoNow">Undo</KeyButton>
      <KeyButton keys="Alt+H" look="link" @press="hide">Hide</KeyButton>
    </div>
  </div>
</template>
