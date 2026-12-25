<script setup lang="ts">
// SQL to read and to edit, in the editor that documents have (`editor/editor.ts`): what it holds is
// the text to the letter, with each line's end.
import { onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf } from '../api'
import type { Editor } from '../editor/editor'
import { openWhenLoaded, UNTAKEN } from '../editor/load'
import ErrorBox from './ErrorBox.vue'

const props = defineProps<{ label: string; readOnly?: boolean }>()
const text = defineModel<string>({ required: true })
const box = useTemplateRef('box')
const failure = shallowRef<Failure | null>(null)
const open = ref(false)
const missed = ref(false)
let editor: Editor | null = null

onMounted(async () => {
  try {
    editor = await openWhenLoaded(() => box.value && {
      box: box.value, text: text.value, name: props.label, language: 'sql', readOnly: props.readOnly,
      typed() { if (editor) text.value = editor.text() }, untaken(is) { missed.value = is },
    })
    open.value = !!editor
  } catch (error) {
    failure.value = failureOf(error)
  }
})
onBeforeUnmount(() => editor?.close())
defineExpose({ focus: () => editor?.focus() })
watch(text, (now) => { if (editor && editor.text() !== now) editor.show(now) }, { flush: 'post' })
watch(() => props.readOnly, (on) => editor?.fix(on))
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <p v-else-if="!open" class="muted">Opening the text…</p>
  <p v-if="missed" class="unkept" role="alert">{{ UNTAKEN }}.</p>
  <div v-show="open" ref="box" class="sql" :class="{ 'is-fixed': readOnly }" />
</template>
