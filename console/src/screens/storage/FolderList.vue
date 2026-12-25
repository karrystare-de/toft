<script setup lang="ts">
// A folder of a scope: its folders and files, a part at a time. storage lists them, and refuses
// whatever leads out of the scope; a link in it shows, and is not opened from here.
import { computed, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useAsked } from '../../behind'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { pageIn, withQuery } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { touched } from './scopes'
import { COUNTED, type Entry, type Folder } from './shapes'

const props = defineProps<{ level: string; scope: string; name: string; fixed: boolean }>()
const emit = defineEmits<{ trash: [path: string] }>()

const { filters, typing } = useFilters(['dir'], ['name'])
const text = typing('name')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const total = shallowRef(0)
useKept('total', total)
/** An entry, with the folder it is in: what is pressed in its row is about that one. */
type Row = Entry & { dir: string }
const { rows: found, more, failure, loading, loadingMore, full, loadMore, now } = useSortedList<Row, { dir: string; name: string }>({
  question: () => filters.value,
  ask: async ({ dir, name }, limit, signal) => {
    const folder = await get<Folder>(inLevel(props.level, 'storage', 'scopes', props.scope, 'files'), { dir, name, limit }, signal)
    total.value = folder.total
    return { rows: folder.entries.map((entry) => ({ ...entry, dir })), more: folder.more }
  },
  every: () => 15_000,
  own: 'failure',
})
watch(touched, () => void now())
const here = computed(() => pageIn(props.level, 'storage', 'scopes', props.scope))
function sizeOf({ bytes, entries }: Row): string {
  if (entries === null) return bytes === null ? '–' : humanSize(bytes)
  return `${entries.toLocaleString('en')} ${entries === 1 ? 'entry' : 'entries'}${entries >= COUNTED ? ' or more' : ''}`
}
const pathOf = ({ dir, name }: Row) => (dir ? `${dir}/${name}` : name)
useAsked({ entered: (path) => path === filters.value.dir })
/** None of the folder that was left, while the one that shows is still read. */
const rows = computed(() => found.value.filter(({ dir }) => dir === filters.value.dir))
/** Each folder from the scope down to the one that shows. */
const crumbs = computed(() => {
  const parts = filters.value.dir.split('/').filter(Boolean)
  return parts.map((part, at) => ({ part, dir: parts.slice(0, at + 1).join('/') }))
})
</script>

<template>
  <div class="row">
    <div class="crumbs folders grow" role="navigation" aria-label="Folders above">
      <RouterLink class="mono" :to="here">{{ visible(name) }}</RouterLink>
      <template v-for="crumb in crumbs" :key="crumb.dir"><span aria-hidden="true">/</span><RouterLink class="mono" :to="withQuery(here, { dir: crumb.dir })">{{ visible(crumb.part) }}</RouterLink></template>
    </div>
    <label class="field short">
      <ShapeIcon shape="search" />
      <input ref="textBox" v-model="text" type="search" aria-label="Filter this folder" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Part of a name"><KeyHint act="filter" />
    </label>
  </div>
  <ErrorBox v-if="failure" :issue="failure" />
  <div v-else-if="rows.length" class="scroll">
    <table class="files" :aria-label="`In ${[name, ...crumbs.map(({ part }) => part)].map(visible).join('/')}`">
      <thead><tr><th scope="col">Name</th><th scope="col">Size</th><th scope="col">Modified</th><th v-if="!fixed" scope="col">Action</th></tr></thead>
      <tbody>
        <tr v-for="entry in rows" :key="entry.name" :data-row="pathOf(entry)">
          <td>
            <div class="named mono">
              <ShapeIcon :shape="entry.kind === 'folder' ? 'folder' : entry.kind === 'file' ? 'file' : 'link'" />
              <RouterLink v-if="entry.kind === 'folder' && !entry.why" :to="withQuery(here, { dir: pathOf(entry) })">{{ visible(entry.name) }}</RouterLink>
              <span v-else>{{ visible(entry.name) }}</span>
              <span v-if="entry.why || entry.kind === 'link'" class="pill is-quiet" :title="visible(entry.why ?? '')">{{ entry.kind === 'link' ? 'link: not opened here' : 'toft can’t open it' }}</span>
            </div>
          </td>
          <td>{{ sizeOf(entry) }}</td>
          <td class="muted" :title="wholeMoment(entry.modified)">{{ ago(entry.modified) }}</td>
          <td v-if="!fixed"><KeyButton v-if="!entry.why" alike small look="danger" @press="emit('trash', pathOf(entry))">Trash…<span class="hidden"> {{ visible(entry.name) }}</span></KeyButton></td>
        </tr>
      </tbody>
    </table>
  </div>
  <EmptyState v-else-if="!loading && filters.name" title="Nothing here has such a name"><span>The filter looks in this folder only. Clear it to see all of it.</span></EmptyState>
  <EmptyState v-else-if="!loading" title="This folder is empty"><span v-if="!fixed">Bring files in with Copy in…, or write one with <code>storage.write_file</code>.</span></EmptyState>
  <p v-else class="muted">Reading the folder…</p>
  <div v-if="more && rows.length" class="row">
    <KeyButton v-if="!full" act="showMore" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More of this folder</KeyButton>
    <span class="muted small" data-rest>{{ rows.length }} of {{ total }} shown{{ full ? `: the list stops at ${MOST}, and a filter finds the others` : '' }}</span>
  </div>
</template>
