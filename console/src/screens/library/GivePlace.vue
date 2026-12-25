<script setup lang="ts">
// Where a form is given files: dropped on it, picked, or named by a path of this computer.
import { ref, shallowRef, useId, useTemplateRef } from 'vue'
import { type Failure, failureOf } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import { useKey } from '../../keys'

const props = defineProps<{
  /** One file, not several. */
  one?: boolean
  /** Take the file at a path; it throws why not. */
  look: (path: string) => Promise<void>
}>()
const emit = defineEmits<{ take: [files: File[]] }>()
const id = useId()
const picker = useTemplateRef('picker')
const pick = useTemplateRef('pick')
function picked(event: Event): void {
  const input = event.target as HTMLInputElement
  const files = [...input.files ?? []]
  input.value = '' // the same ones may be picked again
  if (files.length) emit('take', files)
}

const pathBox = useTemplateRef('pathBox')
const path = ref('')
const refused = shallowRef<Failure | null>(null)
const taking = ref(false)
const onPath = () => document.activeElement === pathBox.value
useKey(() => 'path', () => pathBox.value?.focus(), { does: () => 'To the path' })
async function takePath(): Promise<void> {
  if (taking.value) return
  taking.value = true
  const asked = path.value
  try {
    await props.look(asked.trim().replace(/^"(.*)"$/, '$1')) // quoted, as "Copy as path" gives it
    refused.value = null
    if (path.value === asked) path.value = ''
  } catch (error) {
    refused.value = failureOf(error)
    if (path.value !== asked) refused.value = null // it was of what was typed before
  } finally {
    taking.value = false
  }
}
defineExpose({ focus: () => pick.value?.focus() })
</script>

<template>
  <div class="drop-here">
    <span>{{ one ? 'Drop the file here' : 'Drop files here' }}</span><span class="muted">or</span>
    <KeyButton ref="pick" act="pickFiles" @press="picker?.click()">{{ one ? 'Pick the file…' : 'Pick files…' }}</KeyButton>
    <input ref="picker" type="file" :multiple="!one" hidden tabindex="-1" :aria-label="one ? 'The file' : 'Files to add'" autocomplete="one-time-code" form="nowhere" @change="picked">
  </div>
  <div class="row path-row">
    <label class="muted" :for="id">or a path on this computer</label><KeyHint act="path" />
    <input :id="id" ref="pathBox" v-model="path" class="line grow mono" type="text" maxlength="4000" spellcheck="false" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!refused || undefined" @input="refused = null">
    <KeyButton act="confirm" :key-when="onPath" :unavailable="taking ? 'toft looks for it' : path.trim() ? null : 'Type its path first'" @press="takePath">Take it</KeyButton>
  </div>
  <ErrorBox v-if="refused" :issue="refused" />
</template>
