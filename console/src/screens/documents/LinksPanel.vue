<script setup lang="ts">
// What a document links to and what links to it: those of its artifact. Before them, in its slot, the
// links of its text that lead nowhere (`BrokenLinks.vue`).
import { nextTick, ref, useTemplateRef, watch } from 'vue'
import type { Changes } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import LinksCard from '../artifacts/LinksCard.vue'
import type { ArtifactPage } from '../artifacts/shapes'
import { useWords } from '../artifacts/words'

const props = defineProps<{ level: string; page: ArtifactPage | null; fixed: string | null; changes: Changes }>()
const words = useWords(props.level)
const adding = ref(false)
const addButton = useTemplateRef('addButton')
watch(adding, (open) => { if (!open) void nextTick(() => addButton.value?.focus()) })
</script>

<template>
  <slot />
  <div v-if="!adding" class="row"><KeyButton ref="addButton" act="addLink" small :unavailable="fixed" @press="adding = true">Add link</KeyButton></div>
  <LinksCard v-if="page" v-model:adding="adding" :level="level" :artifact="page.artifact" :links="page.links" :types="words.links" :fixed="fixed" :changes="changes" />
</template>
