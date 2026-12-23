<script setup lang="ts">
// What an artifact is for, and its tags.
import { nextTick, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import type { Change } from '../../changes'
import type { Artifact } from './shapes'
import TagsRow from './TagsRow.vue'
import TextForm from './TextForm.vue'

const props = defineProps<{ level: string; artifact: Artifact; fixed: string | null; change: Change }>()
const editing = ref(false)
const editButton = useTemplateRef('editButton')

async function close(): Promise<void> {
  editing.value = false
  await nextTick()
  editButton.value?.focus()
}
async function save(text: string): Promise<void> {
  if (await props.change(['artifacts', props.artifact.id, 'describe'], { text }, `Described ${props.artifact.name} (artifacts.describe).`)) await close()
}
</script>

<template>
  <section class="card" aria-label="Description">
    <div class="row">
      <h2 class="grow">Description</h2>
      <KeyButton v-if="!editing" ref="editButton" keys="Alt+E" small :unavailable="fixed" @press="editing = true">Edit</KeyButton>
    </div>
    <TextForm v-if="editing" :text="artifact.description ?? ''" @save="save" @cancel="close" />
    <p v-else-if="artifact.description" class="described">{{ visible(artifact.description) }}</p>
    <p v-else class="muted">No description yet{{ fixed ? '' : ': Edit adds one, and search finds its words' }}.</p>
    <TagsRow :id="artifact.id" :level="level" :tags="artifact.tags" :fixed="fixed" :change="change" />
  </section>
</template>
