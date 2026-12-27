<script setup lang="ts">
// A document in the trash: until when it can be brought back, and the way back, under its own
// title or another when one took that meanwhile.
import { nextTick, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import NameForm from '../artifacts/NameForm.vue'

defineProps<{ title: string; until: string | null; unavailable: string | null }>()
const emit = defineEmits<{ restore: [title?: string] }>()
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
    <NameForm v-if="naming" label="Another title for it" does="Restore" :begin="title" @save="(other) => emit('restore', other)" @cancel="close" />
    <template v-else>
      <KeyButton ref="button" act="restore" look="main" :unavailable="unavailable" @press="emit('restore')">Restore</KeyButton>
      <KeyButton alike :unavailable="unavailable" @press="naming = true">Restore under another title…</KeyButton>
    </template>
  </div>
</template>
