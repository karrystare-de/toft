<script setup lang="ts">
// What an artifact is for, and its tags.
import { computed, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import TextForm from '../../components/TextForm.vue'
import type { Change } from '../../changes'
import { focusIfLost } from '../../focus'
import { visible } from '../../text'
import type { Artifact } from './shapes'
import TagsRow from './TagsRow.vue'

const props = defineProps<{ level: string; artifact: Artifact; fixed: string | null; change: Change; then: () => unknown }>()
const editing = ref(false)
const editButton = useTemplateRef('editButton')
/** One of personal's is typed on in Personal alone. */
const place = computed(() => {
  const { level, artifact: { id, name } } = props
  return level !== 'personal' && id.startsWith('personal:') ? null : { level, save: 'artifacts.describe', of: id, name: `the description of ${name}` }
})
</script>

<template>
  <section class="card" aria-label="Description">
    <div class="row">
      <h2 class="grow">Description</h2>
      <KeyButton v-if="!editing" ref="editButton" act="edit" small :unavailable="fixed" @press="editing = true">Edit</KeyButton>
    </div>
    <TextForm
      v-model:open="editing" :place="place" param="text" :now="artifact.description ?? ''" :at="['artifacts', artifact.id, 'describe']" :said="() => `Described ${visible(artifact.name)} (artifacts.describe).`"
      :then="then" label="Description" opens="Edit" :maxlength="2000" :fixed="fixed" @closed="focusIfLost(editButton)"
    />
    <template v-if="!editing">
      <p v-if="artifact.description" class="described">{{ visible(artifact.description) }}</p>
      <p v-else class="muted">No description yet{{ fixed ? '' : ': Edit adds one, and search finds its words' }}.</p>
    </template>
    <TagsRow :id="artifact.id" :level="level" :tags="artifact.tags" :fixed="fixed" :change="change" />
  </section>
</template>
