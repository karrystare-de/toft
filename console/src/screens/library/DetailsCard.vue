<script setup lang="ts">
// Where a file came from, its tags, and what it is.
import { computed, onBeforeUnmount, useTemplateRef } from 'vue'
import KeyHint from '../../components/KeyHint.vue'
import type { Changes } from '../../changes'
import { useKey } from '../../keys'
import { labelOf, pageIn, withQuery } from '../../levels'
import { visible } from '../../text'
import { when, wholeMoment } from '../../time'
import { askBeforeLosing } from '../../unsaved'
import TagsRow from '../artifacts/TagsRow.vue'
import { useLeft } from './acts'
import { type LibraryFile } from './shapes'

const props = defineProps<{ level: string; file: LibraryFile; fixed: string | null; picture: string | null; changes: Changes; keep: (source: string, began: string) => Promise<boolean> }>()
const { text, dirty, leave, drop } = useLeft(() => props.file.source ?? '', (source, began) => props.keep(source, began))
const box = useTemplateRef('box')
useKey(() => (props.fixed ? undefined : 'source'), () => { box.value?.focus(); box.value?.select() }, { does: () => 'To its source' })
askBeforeLosing(() => dirty.value)
onBeforeUnmount(() => void leave()) // the page was left with the focus in it

const address = computed(() => (/^https?:\/\/[^\s]+$/i.test(props.file.source ?? '') ? props.file.source : null))
const theirs = computed(() => props.level !== 'personal' && props.file.level === 'personal')
const facts = computed((): [string, string, string?][] => [
  ['File', visible(props.file.name)],
  ['Type', visible(props.file.type)],
  ['Size', props.file.size, `${props.file.bytes.toLocaleString('en-US')} bytes`],
  ...(props.picture ? [['Picture', props.picture] as [string, string]] : []),
  ['Level', theirs.value ? 'Personal' : visible(labelOf(props.level))],
  ['Added', when(props.file.added_at), wholeMoment(props.file.added_at)],
])
</script>

<template>
  <section class="card details" aria-label="Details">
    <h2>Details</h2>
    <div class="stack of-file">
      <div class="row tight source-head">
        <span class="muted">Source</span>
        <a v-if="address" class="small" :href="address" target="_blank" rel="noopener noreferrer">Open it ↗</a>
        <KeyHint v-if="!fixed" act="source" />
      </div>
      <template v-if="!fixed">
        <input ref="box" v-model="text" class="line" type="text" maxlength="1000" aria-label="Source" placeholder="An address, or who sent it" autocomplete="one-time-code" form="nowhere" @blur="leave" @keydown.enter.prevent="box?.blur()" @keydown.esc.stop.prevent="drop">
        <span class="muted small">Kept when you leave the field; Esc puts it back.</span>
      </template>
      <span v-else :class="{ muted: !file.source }">{{ visible(file.source ?? 'none') }}</span>
    </div>
    <TagsRow :id="file.id" :level="level" :tags="file.tags" :fixed="fixed" :changes="changes" :of="(tag) => withQuery(pageIn(level, 'library'), { tags: tag })" />
    <dl class="file-facts">
      <template v-for="[name, value, tip] in facts" :key="name"><dt>{{ name }}</dt><dd :title="tip">{{ value }}</dd></template>
    </dl>
  </section>
</template>
