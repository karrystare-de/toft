<script setup lang="ts">
// Where a form is given files: dropped on it, picked, or named by a path of this computer.
import { useId, useTemplateRef } from 'vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import { useForm } from '../../forms'
import { useKey } from '../../keys'
import { visible } from '../../text'

const props = defineProps<{
  level: string
  /** What the files are for: a path that is typed and not taken yet is there again in that form. */
  of: string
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
const form = useForm({ level: props.level, form: 'a path', of: props.of, name: 'a path', begins: () => ({ path: '' }), close: () => undefined, first: () => pathBox.value })
const { now } = form
const onPath = () => document.activeElement === pathBox.value
useKey(() => 'path', () => pathBox.value?.focus(), { does: () => 'To the path' })
const typed = () => now.path.trim().replace(/^"(.*)"$/, '$1') // quoted, as "Copy as path" gives it
function takePath(): void {
  const path = typed()
  void form.send(async () => {
    await props.look(path)
    return true
  }, { what: visible(path), done: 'taken' })
}
/** `waits`: a path that is typed and not given yet; '' for none. */
defineExpose({ waits: () => (form.going ? '' : typed()), focus: () => pick.value?.focus() })
</script>

<template>
  <div class="stack">
    <div class="drop-here">
      <span>{{ one ? 'Drop the file here' : 'Drop files here' }}</span><span class="muted">or</span>
      <KeyButton ref="pick" act="pickFiles" @press="picker?.click()">{{ one ? 'Pick the file…' : 'Pick files…' }}</KeyButton>
      <input ref="picker" type="file" :multiple="!one" hidden tabindex="-1" :aria-label="one ? 'The file' : 'Files to add'" autocomplete="one-time-code" form="nowhere" @change="picked">
    </div>
    <div class="row path-row">
      <label class="muted" :for="id">or a path on this computer</label><KeyHint act="path" />
      <input :id="id" ref="pathBox" v-model="now.path" class="line grow mono" type="text" maxlength="4000" spellcheck="false" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!form.refused || undefined" @input="form.refused = null">
      <KeyButton act="confirm" :key-when="onPath" :unavailable="form.going ? 'toft looks for it' : now.path.trim() ? null : 'Type its path first'" @press="takePath">Take it</KeyButton>
    </div>
    <KeptHere :form="form" />
    <ErrorBox v-if="form.refused" :issue="form.refused" />
  </div>
</template>
