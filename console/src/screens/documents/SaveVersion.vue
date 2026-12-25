<script setup lang="ts">
// Keep the text as a version, under a name or without one.
import { nextTick, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { attempt, tell } from '../../notices'
import NameForm from '../artifacts/NameForm.vue'
import type { Keeper } from './keeper'
import type { Saved } from './shapes'

const props = defineProps<{ keeper: Keeper | null; fixed: string | null }>()
const emit = defineEmits<{ saved: [] }>()
const naming = ref(false)
const button = useTemplateRef('button')
function close(): void {
  naming.value = false
  void nextTick(() => button.value?.focus())
}
async function save(called: string): Promise<void> {
  if (!naming.value) return // the second of a double click
  close()
  let saved: Saved | undefined
  if (!await attempt(async () => (saved = await props.keeper?.keepVersion(called || undefined))) || !saved) return
  const { version, name } = saved
  if (saved.new) tell(`Kept version ${version}${name ? ` “${name}”` : ''} (docs.save).`, { hint: 'Every version stays: Versions compares them, and brings one back.' })
  else tell(called ? `Version ${version} is called “${name}” now (docs.save).` : `Nothing changed since version ${version}.`)
  emit('saved')
}
</script>

<template>
  <NameForm v-if="naming" label="Name this version, or leave it empty" does="Save" optional @save="save" @cancel="close" />
  <KeyButton v-else ref="button" act="keepVersion" :unavailable="fixed" @press="naming = true">Save version</KeyButton>
</template>
