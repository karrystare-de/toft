<script setup lang="ts">
// The notice of the last change, with Undo when it can be undone (`changed` in notices.ts).
import { hide, notice, undoNow } from '../notices'
import { visible } from '../text'
import KeyButton from './KeyButton.vue'
import WarningList from './WarningList.vue'
</script>

<template>
  <div class="notice-place">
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
