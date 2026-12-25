<script setup lang="ts">
// The notice of the last change, with Undo when it can be undone (`changed` in notices.ts), and
// with what may come next. It is in the dialog that is open over the page, while there is one: the
// page behind that takes no press and no key.
import { nextTick, useTemplateRef, watch } from 'vue'
import { focusIfLost } from '../focus'
import { useKeysAnywhere } from '../keys'
import { onTop } from '../modal'
import { actNow, hide, notice, undoNow } from '../notices'
import { visible } from '../text'
import KeyButton from './KeyButton.vue'
import WarningList from './WarningList.vue'

useKeysAnywhere()
// a notice goes with the button that was pressed in it: the focus is then where it was before
const box = useTemplateRef('box')
let before: HTMLElement | null = null
function entered({ relatedTarget }: FocusEvent): void {
  if (relatedTarget instanceof Node && box.value?.contains(relatedTarget)) return
  const had = relatedTarget as HTMLElement | null
  before = had?.shadowRoot?.querySelector<HTMLElement>('[contenteditable=true]') ?? had // an editor's text
}
watch(notice, async () => {
  if (!box.value?.contains(document.activeElement)) return
  await nextTick()
  focusIfLost(before)
  focusIfLost(document.querySelector<HTMLElement>('#main')) // that one is gone, or takes no focus itself
})
</script>

<template>
  <Teleport :to="onTop ?? 'body'" :disabled="!onTop">
    <div ref="box" class="notice-place" @focusin="entered">
      <div v-if="notice" class="notice" :class="{ failed: notice.failed }" :role="notice.failed ? 'alert' : 'status'">
        <span class="notice-said">
          {{ visible(notice.text) }}
          <span v-if="notice.hint" class="notice-hint">{{ visible(notice.hint) }}</span>
          <WarningList :warnings="notice.warnings ?? []" />
        </span>
        <KeyButton v-if="notice.act" keys="Alt+D" look="link" @press="actNow">{{ notice.act.label }}</KeyButton>
        <KeyButton v-if="notice.undo" keys="Alt+Z" look="link" @press="undoNow">Undo</KeyButton>
        <KeyButton keys="Alt+H" look="link" @press="hide">Hide</KeyButton>
      </div>
    </div>
  </Teleport>
</template>
