<script setup lang="ts">
// The editor of a document, on its page. It is asked for when a document is opened, so the other
// pages don't wait for it. What it does with the text is the keeper's (`keeper.ts`).
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { Failure } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import type { Editor, Place } from '../../editor/editor'
import { useKey } from '../../keys'
import { useKept } from '../../visits'
import type { Keeper } from './keeper'

const props = defineProps<{ keeper: Keeper; title: string; readOnly: boolean; first: boolean }>()
const box = useTemplateRef('box')
const failure = shallowRef<Failure | null>(null)
const leftOut = ref<string | null>(null)
const open = ref(false)
const place = shallowRef<Place | null>(null)
useKept('place', place)
let editor: Editor | undefined
let gone = false

onMounted(async () => {
  try {
    const { openEditor } = await import('../../editor/editor')
    if (gone || !box.value) return
    editor = openEditor({
      box: box.value, text: props.keeper.text(), name: `Text of ${props.title}`, readOnly: props.readOnly,
      place: place.value ?? undefined, typed() { props.keeper.typed(); leftOut.value = editor?.leftOut() ?? null },
    })
  } catch {
    failure.value = new Failure({
      code: 'EDITOR_NOT_LOADED',
      message: 'the editor could not be loaded, so the text does not show here',
      hint: 'Reload the page. If the console was stopped, start it again with toft console.',
    })
    return
  }
  const { text, show } = editor
  props.keeper.attach({ text, show: (other) => { show(other); leftOut.value = editor?.leftOut() ?? null } })
  leftOut.value = editor.leftOut()
  open.value = true
  await nextTick() // what is not shown yet takes no focus
  if (props.first) editor?.focus()
})
onBeforeUnmount(() => {
  gone = true
  props.keeper.leave()
  if (editor) place.value = editor.place()
  editor?.close()
})
watch(() => props.readOnly, (on) => editor?.fix(on))
const focus = () => editor?.focus()
useKey(() => 'Alt+E', focus)
defineExpose({ focus })
</script>

<template>
  <section class="editor-side" aria-label="Text">
    <ErrorBox v-if="failure" :issue="failure" />
    <p v-else-if="!open" class="muted">Opening the text…</p>
    <div v-show="open" ref="box" class="editor" />
    <p v-if="open" class="muted small editor-foot">
      <template v-if="leftOut">{{ leftOut }} </template>
      <template v-if="readOnly">Read-only here. Ctrl+F finds in the text.</template>
      <template v-else>Markdown. Tab leaves the text, Alt+E goes to it. Ctrl+] and Ctrl+[ move a line in and out, Ctrl+F finds.</template>
    </p>
  </section>
</template>
