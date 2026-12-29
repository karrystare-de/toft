<script setup lang="ts">
// The tags of an artifact, on one line: each can be taken off, and one more put on.
import { nextTick, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import type { Failure } from '../../api'
import type { Changes } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { focusIfLost } from '../../focus'
import { visible } from '../../text'
import NameForm from './NameForm.vue'

const props = defineProps<{
  level: string; id: string; tags: string[]; fixed: string | null; changes: Changes
  /** The address of all there is with a tag, where a page has one. */
  of?: (tag: string) => string
}>()
const tagging = ref(false)
const tagButton = useTemplateRef('tagButton')

async function close(): Promise<void> {
  tagging.value = false
  await nextTick()
  tagButton.value?.focus()
}
function tag(text: string, _: string, refused: (why: Failure) => void): Promise<boolean> {
  const name = text.replace(/^#/, '')
  return props.changes.inTurn(['artifacts', props.id, 'tag'], { tags: [name] }, `Tagged #${name} (artifacts.tag).`, refused)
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
    <NameForm v-if="tagging" :level="level" form="artifacts.tag" :of="id" called="a tag" label="A tag; it may be nested: orders/daily" does="Add tag" :tag-of="level" :had="tags" :maxlength="100" :save="tag" @cancel="close" />
    <KeyButton v-else ref="tagButton" act="tag" small :unavailable="fixed" @press="tagging = true">Tag</KeyButton>
  </div>
</template>
