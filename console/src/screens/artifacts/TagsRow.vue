<script setup lang="ts">
// The tags of an artifact, on one line: each can be taken off, and one more put on.
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import type { Changes } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { focusIfLost } from '../../focus'
import { attempt } from '../../notices'
import { visible } from '../../text'
import NameForm from './NameForm.vue'
import type { ArtifactCount } from './shapes'

const props = defineProps<{
  level: string; id: string; tags: string[]; fixed: string | null; changes: Changes
  /** The address of all there is with a tag, where a page has one. */
  of?: (tag: string) => string
}>()
const tagging = ref(false)
const tagButton = useTemplateRef('tagButton')
const known = shallowRef<string[]>([])

async function close(): Promise<void> {
  tagging.value = false
  await nextTick()
  tagButton.value?.focus()
}
async function start(): Promise<void> {
  tagging.value = true
  await attempt(async () => {
    const { counts } = await get<{ counts: ArtifactCount[] }>(inLevel(props.level, 'artifacts', 'counts'), { level: 'all', status: 'all' })
    known.value = counts.filter(({ filter, value }) => filter === 'tag' && value && !props.tags.includes(value)).map(({ value }) => value ?? '')
  })
}
async function tag(text: string): Promise<void> {
  const name = text.replace(/^#/, '')
  if (await props.changes.change(['artifacts', props.id, 'tag'], { tags: [name] }, `Tagged #${name} (artifacts.tag).`)) await close()
}
async function untag(name: string): Promise<void> {
  await props.changes.changeOf(`#${name}`, ['artifacts', props.id, 'untag'], { tags: [name] }, `Removed the tag #${name} (artifacts.untag).`)
  await nextTick()
  focusIfLost(tagButton.value) // the button is gone with its tag
}
</script>

<template>
  <div class="row tight">
    <span class="muted">Tags</span>
    <span v-for="name in tags" :key="name" class="tag">
      {{ of ? '' : `#${visible(name)}` }}<RouterLink v-if="of" :to="of(name)">#{{ visible(name) }}<span class="hidden">: every file with this tag</span></RouterLink>
      <KeyButton v-if="!fixed" alike look="bare" :label="`Remove the tag ${visible(name)}`" :unavailable="changes.makingOf(`#${name}`)" @press="untag(name)">×</KeyButton>
    </span>
    <span v-if="!tags.length && !tagging" class="muted">none</span>
    <NameForm v-if="tagging" label="A tag; it may be nested: orders/daily" does="Add tag" :suggestions="known" :maxlength="100" @save="tag" @cancel="close" />
    <KeyButton v-else ref="tagButton" act="tag" small :unavailable="fixed" @press="start">Tag</KeyButton>
  </div>
</template>
