<script setup lang="ts">
// A document in the trash: until when it can be brought back, and the way back, under its own
// title or another when one took that meanwhile.
import { nextTick, ref, useTemplateRef } from 'vue'
import type { Failure } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import { visible } from '../../text'
import NameForm from '../artifacts/NameForm.vue'

defineProps<{ level: string; of: string; title: string; until: string | null; unavailable: string | null; restore: (title?: string, began?: string, refused?: (why: Failure) => void) => Promise<boolean> }>()
const naming = ref(false)
const button = useTemplateRef('button')
function close(): void {
  naming.value = false
  void nextTick(() => button.value?.focus())
}
defineExpose({ focus: () => button.value?.focus() })
</script>

<template>
  <div class="warnings row trash-note">
    <span class="grow"><b>In the trash.</b> It can be restored until <TimeOf :at="until" />, with its text and every version.</span>
    <NameForm v-if="naming" :level="level" form="docs.restore" types-on :of="of" :called="`another title for “${visible(title)}”`" label="Another title for it" does="Restore" :begin="title" :save="restore" @cancel="close" />
    <template v-else>
      <KeyButton ref="button" act="restore" look="main" :unavailable="unavailable" @press="restore()">Restore</KeyButton>
      <KeyButton alike :unavailable="unavailable" @press="naming = true">Restore under another title…</KeyButton>
    </template>
  </div>
</template>
