<script setup lang="ts">
// What is in one folder of the project, and in each folder of it that is opened. A folder is asked
// for when it is opened, and as much of it as is asked for.
import { computed, ref, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { usePoll } from '../../poll'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { number } from '../lakes/words'
import { COUNTED } from '../storage/shapes'
import type { Entry, Folder } from './shapes'

const [FIRST, MORE, MOST] = [200, 1000, 5000]
const props = defineProps<{
  level: string; scope: string
  /** Its path in the project; '' for the project's own. */
  dir: string
  /** It is asked for again when this changes. */
  fresh: number
}>()
const open = defineModel<string[]>('open', { required: true })
const found = shallowRef<Folder | null>(null)
useKept(`files in ${props.dir}`, found)
const limit = ref(Math.min(MOST, Math.max(FIRST, found.value?.entries.length ?? 0)))
const { failure } = usePoll<Folder>({
  ask: (signal) => get(inLevel(props.level, 'projects', 'project', props.scope, 'files'), { dir: props.dir, limit: limit.value }, signal),
  got: (answer) => { found.value = answer },
  every: () => null,
  key: () => [limit.value, props.fresh].join(),
  own: 'all',
})
const pathOf = ({ name }: Entry) => (props.dir ? `${props.dir}/${name}` : name)
const isOpen = (entry: Entry) => open.value.includes(pathOf(entry))
function toggle(entry: Entry): void {
  const path = pathOf(entry)
  open.value = isOpen(entry) ? open.value.filter((one) => one !== path) : [...open.value, path]
}
const notes = computed(() => {
  const { left_out: out = 0 } = found.value ?? {}
  return out ? `${number(out)} left out: git ignores ${out === 1 ? 'it' : 'them'}, or toft made ${out === 1 ? 'it' : 'them'}.` : ''
})
const said = ({ kind, bytes, entries, why }: Entry) => why ?? (kind === 'folder' ? (entries === null ? '' : `${number(entries)}${entries >= COUNTED ? ' or more' : ''} in it`) : bytes === null ? '' : humanSize(bytes))
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <p v-else-if="!found" class="muted small">Reading it…</p>
  <ul v-if="found" class="project-files">
    <li v-for="entry in found.entries" :key="entry.name">
      <div class="project-file">
        <KeyButton v-if="entry.kind === 'folder' && !entry.why" alike look="bare" :aria-expanded="isOpen(entry)" @press="toggle(entry)"><ShapeIcon shape="folder" /><span class="mono">{{ visible(entry.name) }}/</span></KeyButton>
        <template v-else><ShapeIcon :shape="entry.kind === 'folder' ? 'folder' : entry.kind === 'link' ? 'link' : 'file'" /><span class="mono">{{ visible(entry.name) }}</span></template>
        <span class="muted small" :title="wholeMoment(entry.modified)">{{ visible(said(entry)) }}</span>
      </div>
      <FolderRows v-if="isOpen(entry)" v-model:open="open" :level="level" :scope="scope" :dir="pathOf(entry)" :fresh="fresh" />
    </li>
    <li v-if="!found.entries.length" class="muted small">{{ notes ? 'Nothing else is in it.' : 'It is empty.' }}</li>
    <li v-if="found.more" class="row small">
      <span class="muted">{{ number(found.entries.length) }} of {{ number(found.total) }} shown.</span>
      <KeyButton v-if="limit < MOST" alike small @press="limit = Math.min(MOST, limit + MORE)">Show more<span class="hidden"> of {{ dir ? visible(dir) : 'the project' }}</span></KeyButton>
      <span v-else class="muted">The rest shows in VS Code.</span>
    </li>
    <li v-if="notes" class="muted small">{{ notes }}</li>
  </ul>
</template>
