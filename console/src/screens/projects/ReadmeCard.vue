<script setup lang="ts">
// The project's README as documents show their text, and read-only: no script in it runs, and no
// picture is fetched (`editor/editor.ts`).
import { onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import type { Editor } from '../../editor/editor'
import { openWhenLoaded } from '../../editor/load'
import { visible } from '../../text'
import type { Project } from './shapes'

const props = defineProps<{ readme: NonNullable<Project['readme']> }>()
const box = useTemplateRef('box')
const failure = shallowRef<Failure | null>(null)
const open = ref(false)
let editor: Editor | null = null
onMounted(async () => {
  try {
    editor = await openWhenLoaded(() => box.value && {
      box: box.value, text: props.readme.text, name: `Text of ${props.readme.name}`, readOnly: true, typed() {}, untaken() {},
    })
    open.value = !!editor
  } catch (error) {
    failure.value = failureOf(error)
  }
})
onBeforeUnmount(() => editor?.close())
watch(() => props.readme.text, (now) => { if (editor && editor.text() !== now) editor.show(now) })
</script>

<template>
  <section class="card" aria-label="README">
    <div class="row"><h2>{{ visible(readme.name) }}</h2><span class="muted small">read-only here; edit it in VS Code</span></div>
    <ErrorBox v-if="failure" :issue="failure" />
    <p v-else-if="!open" class="muted">Opening the text…</p>
    <div v-show="open" ref="box" class="project-readme" />
    <p v-if="readme.more" class="muted small">It is long: this is its start.</p>
  </section>
</template>
