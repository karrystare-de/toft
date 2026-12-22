<script setup lang="ts">
// What an artifact is for, and its tags.
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { attempt } from '../../notices'
import { visible } from '../../text'
import type { useChanges } from './changes'
import NameForm from './NameForm.vue'
import type { Artifact, ArtifactCount } from './shapes'
import TextForm from './TextForm.vue'

const props = defineProps<{ level: string; artifact: Artifact; fixed: string | null; change: ReturnType<typeof useChanges> }>()
const editing = ref(false)
const editButton = useTemplateRef('editButton')
const tagging = ref(false)
const tagButton = useTemplateRef('tagButton')
const known = shallowRef<string[]>([])
async function close(what: 'text' | 'tag'): Promise<void> {
  editing.value = tagging.value = false
  await nextTick()
  if (what === 'text') editButton.value?.focus()
  else tagButton.value?.focus()
}
async function save(text: string): Promise<void> {
  if (await props.change(['artifacts', props.artifact.id, 'describe'], { text }, `Described ${props.artifact.name} (artifacts.describe).`)) await close('text')
}
async function startTag(): Promise<void> {
  tagging.value = true
  await attempt(async () => {
    const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(props.level, 'artifacts', 'counts'), { level: 'all', status: 'all' })
    known.value = counts.filter(({ filter, value }) => filter === 'tag' && value && !props.artifact.tags.includes(value)).map(({ value }) => value ?? '')
  })
}
async function tag(text: string): Promise<void> {
  const name = text.replace(/^#/, '')
  if (await props.change(['artifacts', props.artifact.id, 'tag'], { tags: [name] }, `Tagged #${name} (artifacts.tag).`)) await close('tag')
}
async function untag(name: string): Promise<void> {
  await props.change(['artifacts', props.artifact.id, 'untag'], { tags: [name] }, `Removed the tag #${name} (artifacts.untag).`)
  tagButton.value?.focus()
}
</script>

<template>
  <section class="card" aria-label="Description">
    <div class="row">
      <h2 class="grow">Description</h2>
      <KeyButton v-if="!editing" ref="editButton" keys="Alt+E" small :unavailable="fixed" @press="editing = true">Edit</KeyButton>
    </div>
    <TextForm v-if="editing" :text="artifact.description ?? ''" @save="save" @cancel="close('text')" />
    <p v-else-if="artifact.description" class="described">{{ visible(artifact.description) }}</p>
    <p v-else class="muted">No description yet{{ fixed ? '' : ': Edit adds one, and search finds its words' }}.</p>
    <div class="row tight">
      <span class="muted">Tags</span>
      <span v-for="name in artifact.tags" :key="name" class="tag">
        #{{ visible(name) }}
        <KeyButton v-if="!fixed" alike look="bare" :label="`Remove the tag ${visible(name)}`" @press="untag(name)">×</KeyButton>
      </span>
      <span v-if="!artifact.tags.length && !tagging" class="muted">none</span>
      <NameForm v-if="tagging" label="A tag; it may be nested: orders/daily" act="Add tag" :suggestions="known" :maxlength="100" @save="tag" @cancel="close('tag')" />
      <KeyButton v-else ref="tagButton" keys="Alt+G" small :unavailable="fixed" @press="startTag">Tag</KeyButton>
    </div>
  </section>
</template>
