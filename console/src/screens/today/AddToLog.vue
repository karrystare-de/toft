<script setup lang="ts">
// A line that goes into the day's log with the time in front of it. The field is free at once for the
// next one; a line that was refused, or not sent before its reader left, is there again.
import { useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import { focusedNow } from '../../keys'
import { useUnsent } from '../../unsent'

const props = defineProps<{ add: (text: string) => Promise<boolean> }>()
const MOST = 1000 // characters
const { text: typed, refused, taken } = useUnsent('a line for the log')
const field = useTemplateRef('field')
async function send(): Promise<void> {
  field.value?.focus()
  const line = typed.value.trim()
  if (!line) return
  typed.value = ''
  if (await props.add(line)) taken(line)
  else refused(line)
}
/** Go to the field, with `text` in it before what is typed there: its reader sends it. */
function start(text = ''): void {
  if (text && !typed.value.startsWith(text)) typed.value = `${text}${typed.value}`
  field.value?.focus()
}
defineExpose({ start })
</script>

<template>
  <div class="row tight day-add">
    <input ref="field" v-model="typed" type="text" class="line grow" aria-label="A line for the log" placeholder="Add a line to the log" :maxlength="MOST" autocomplete="one-time-code" form="nowhere" @keydown.enter.prevent="send">
    <KeyHint act="add" /><KeyButton act="confirm" :key-when="() => field === focusedNow()" @press="send">Add</KeyButton>
  </div>
</template>
