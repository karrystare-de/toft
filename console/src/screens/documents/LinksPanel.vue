<script setup lang="ts">
// What a document links to and what links to it: those of its artifact.
import { nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import type { Change } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { usePoll } from '../../poll'
import LinksCard from '../artifacts/LinksCard.vue'
import type { ArtifactPage } from '../artifacts/shapes'
import { useWords } from '../artifacts/words'

const props = defineProps<{ level: string; id: string; fixed: string | null; change: Change; changes: number }>()
const page = shallowRef<ArtifactPage | null>(null)
usePoll<ArtifactPage>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => 30_000,
  key: () => props.changes,
})
const words = useWords(props.level)
const adding = ref(false)
const addButton = useTemplateRef('addButton')
watch(adding, (open) => { if (!open) void nextTick(() => addButton.value?.focus()) })
</script>

<template>
  <div v-if="!adding" class="row"><KeyButton ref="addButton" keys="Alt+O" small :unavailable="fixed" @press="adding = true">Add link</KeyButton></div>
  <LinksCard v-if="page" v-model:adding="adding" :level="level" :artifact="page.artifact" :links="page.links" :types="words.links" :fixed="fixed" :change="change" />
</template>
