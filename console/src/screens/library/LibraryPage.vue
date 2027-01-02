<script setup lang="ts">
// Screen 12: a level's library, and personal's read-only beside it: papers, pictures and exports,
// what each is, and which documents show it.
import { computed, nextTick, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import FiltersPlace from '../../components/FiltersPlace.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageFilters from '../../components/PageFilters.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { nextAct, tellFailure } from '../../notices'
import { usePoll } from '../../poll'
import { humanSize } from '../../size'
import { many as counted, number, visible } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import TagChips from '../artifacts/TagChips.vue'
import { useTags } from '../artifacts/tags'
import { useDocumentChanges } from '../documents/changes'
import AddPlace from './AddPlace.vue'
import CopyingCard from './CopyingCard.vue'
import { queueOf } from './copying'
import { choicesOf, type Column, type Filters, rowsOf, sorted, sortOf, tagsUsed } from './list'
import { bareOf, briefly, type Found, type Line } from './shapes'
import TypeSign from './TypeSign.vue'

const PAGE = 100 // rows the table begins with, and grows by
const props = defineProps<{ level: string }>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')
const shut = computed(() => notActive(props.level))

const { filters: picked, filtered, pick, clear, one, typing } = useFilters(['type', 'level', 'status', 'tags', 'sort'] as const, ['text'])
const filters = computed(() => picked.value as Filters)
const [type, ofLevel, status] = [one('type'), one('level'), one('status')]
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const isTrash = computed(() => filters.value.status === 'trashed')

const found = shallowRef<Found | null>(null)
useKept('library', found)
const { failure, now } = usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'library'), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => 10_000,
})
const files = computed(() => found.value?.files ?? [])
const uses = computed(() => found.value?.uses ?? {})
const queue = queueOf(props.level)
watch(queue.last, () => void now()) // some were added, or taken back

const rows = computed(() => rowsOf(files.value, uses.value, filters.value))
const limit = shallowRef(PAGE)
useKept('limit', limit)
watch(filters, () => { limit.value = PAGE })
const ofStatus = computed(() => rowsOf(files.value, uses.value, { text: '', type: '', level: '', tags: '', sort: '', status: filters.value.status }).length)
const choices = computed(() => choicesOf(files.value, filters.value, labelOf(props.level)))
const tags = useTags(() => filters.value.tags, () => tagsUsed(files.value, filters.value), (tags) => pick({ tags }))

const inUse = computed(() => files.value.filter((line) => line.status === 'active'))
const own = computed(() => inUse.value.filter((line) => (line.level === 'personal') !== inTenant.value))
const theirs = computed(() => inUse.value.length - own.value.length)
const scope = computed(() => {
  if (!found.value) return `The files of ${name.value}.`
  const mine = own.value.length
    ? `${counted(own.value.length, 'file')} in ${name.value}, ${humanSize(own.value.reduce((sum, { bytes }) => sum + (bytes ?? 0), 0))}`
    : `No files in ${name.value} yet`
  if (!inTenant.value) return `${mine}.${own.value.length ? ' Every tenant can show them, and none can change them.' : ''}`
  return `${mine}${theirs.value ? `, and ${theirs.value} of Personal’s, read-only here` : ''}.`
})
const lost = computed(() => own.value.filter((line) => line.missing))
/** Nothing of the level's own, and nothing is looked for: say how it begins. */
const begins = computed(() => !!found.value && !own.value.length && !filtered.value)

const sort = computed(() => sortOf(filters.value.sort))
const HEADS: { column: Column; label: string }[] = [
  { column: 'title', label: 'File' }, { column: 'size', label: 'Size' }, { column: 'used', label: 'Named in' }, { column: 'added', label: 'Added' },
]
const sortBy = (column: Column) => void pick({ sort: sorted(sort.value, column) })
const isPersonals = (line: Line) => inTenant.value && line.level === 'personal'
const from = (line: Line) => visible((line.source ?? '').replace(/^https?:\/\//, ''))

const { changeOf, makingOf } = useDocumentChanges(() => props.level, now, undefined, 'library')
const heading = useTemplateRef('heading')
const open = (id: string) => router.push(pageIn(props.level, 'library', id))
async function restore(line: Line): Promise<void> {
  await changeOf(line.id, ['restore'], () => ({ text: `${briefly(line.title)} is back (docs.library_restore).`, back: ['delete'], left: { status: 'active' } }), {
    // another has its title by now, say: its page brings it back under another
    refused: (failure) => tellFailure(failure, nextAct('Open it', () => open(line.id))),
  })
  await nextTick()
  if (document.activeElement === document.body) heading.value?.focus()
}
const place = useTemplateRef('place')
/** Those that were added show first, whatever was looked for. */
async function begun(): Promise<void> {
  if (filtered.value || filters.value.sort) await router.push(asItIs(pageIn(props.level, 'library')))
  heading.value?.focus({ preventScroll: true })
}
</script>

<template>
  <section class="page library">
    <div class="row">
      <div class="grow">
        <PageTitle ref="heading" tabindex="-1">Library</PageTitle>
        <div class="muted">{{ scope }}</div>
      </div>
      <KeyButton act="add" look="main" :unavailable="shut" @press="place?.open()"><ShapeIcon shape="plus" />Add files</KeyButton>
    </div>
    <AddPlace ref="place" :level="level" @begun="begun" />
    <CopyingCard :queue="queue" />
    <div v-if="lost.length && !isTrash" class="lost row">
      <span class="grow">
        <b>{{ lost.length === 1 ? `The file of ${briefly(visible(lost[0]?.title ?? ''))} is missing.` : `${number(lost.length)} files are missing.` }}</b>
        {{ lost.length === 1 ? 'Its title, tags and links are safe; its page says how to give the file back.' : 'Their titles, tags and links are safe; the page of each says how to give the file back.' }}
      </span>
      <RouterLink v-for="line in lost.slice(0, 5)" :key="line.id" class="button small" :to="pageIn(level, 'library', line.id)">Open {{ lost.length === 1 ? 'it' : briefly(visible(line.title)) }}</RouterLink>
    </div>
    <div v-if="found" class="with-aside">
      <PageFilters :on="[filters.type, filters.level, filters.tags]">
        <ChoiceRow v-model="type" name="Type" act="type" :choices="choices.types" />
        <ChoiceRow v-if="inTenant" v-model="ofLevel" name="Level" act="level" :choices="choices.levels" />
        <TagChips :tags="tags" />
      </PageFilters>
      <div class="stack grow">
        <div class="row">
          <label class="field grow">
            <ShapeIcon shape="search" />
            <input ref="textBox" v-model="text" type="search" aria-label="Find a file" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Find by title, file name, source or tag">
            <KeyHint act="filter" />
          </label>
          <FiltersPlace />
          <span class="muted small" role="status" data-rest>{{ number(Math.min(rows.length, limit)) }} of {{ number(ofStatus) }} shown</span>
          <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear</KeyButton>
        </div>
        <ChoiceRow v-model="status" name="Status" act="status" :choices="choices.statuses" chips />
        <EmptyState v-if="begins" :title="`No files in ${name}’s library yet`">
          <span v-if="shut">{{ shut }}.</span>
          <template v-else>
            <span>Drop files here: a manual, a photo of the whiteboard, an export someone sent. Then any document shows one with <code>![[its title]]</code>.</span>
            <span class="small">Or, in a shell, <TypedCommand :command="`--tenant ${level} docs library-add FILE`" />.</span>
          </template>
        </EmptyState>
        <h2 v-if="begins && rows.length" class="theirs">Personal’s, which every tenant can show</h2>
        <p v-if="isTrash" class="muted">What is moved to the trash can be restored for 30 days. Then the file goes for good.</p>
        <div v-if="rows.length" class="scroll">
          <table class="library-files" aria-label="Files">
            <thead>
              <tr>
                <th v-for="{ column, label } in HEADS" :key="column" scope="col" :class="`col-${column}`" :aria-sort="sort.column === column ? (sort.down ? 'descending' : 'ascending') : undefined">
                  <KeyButton alike look="head" @press="sortBy(column)">{{ column === 'added' && isTrash ? 'Goes for good' : label }}<span v-if="sort.column === column" aria-hidden="true">{{ sort.down ? '↓' : '↑' }}</span></KeyButton>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in rows.slice(0, limit)" :key="line.id" :data-row="line.id" :class="{ 'is-new': queue.last.value.includes(line.id) }">
                <td>
                  <div class="library-file">
                    <TypeSign :name="line.name" :kind="line.kind" :type="line.type" />
                    <div>
                      <div class="row tight">
                        <RouterLink class="strong" :to="pageIn(level, 'library', line.id)">{{ visible(bareOf(line.title)) }}</RouterLink>
                        <LevelDot v-if="isPersonals(line)" personal />
                        <span v-if="line.missing" class="pill is-failed">file missing</span>
                        <StatusPill v-if="line.status !== 'active' && line.status !== 'trashed'" :status="line.status" />
                      </div>
                      <div v-if="line.source" class="muted small source" :title="visible(line.source)">{{ from(line) }}</div>
                      <div v-if="line.tags.length" class="row tight">
                        <KeyButton v-for="tag in line.tags" :key="tag" alike look="bare" small :label="`Only those with the tag ${visible(tag)}`" @press="tags.on.value.includes(tag) || tags.toggle(tag)">#{{ visible(tag) }}</KeyButton>
                      </div>
                    </div>
                  </div>
                </td>
                <td class="size">{{ line.size ?? '–' }}</td>
                <td>
                  <template v-if="uses[line.id]?.length">
                    <RouterLink v-for="use in uses[line.id]?.slice(0, 1)" :key="use.id" :to="openIn(level, { ...use, type: 'document' })">{{ visible(bareOf(use.title)) }}</RouterLink>
                    {{ ' ' }}<RouterLink v-if="(uses[line.id]?.length ?? 0) > 1" class="muted small" :to="pageIn(level, 'library', line.id)">and {{ (uses[line.id]?.length ?? 0) - 1 }} more<span class="hidden">{{ ` documents that name ${visible(bareOf(line.title))}` }}</span></RouterLink>
                  </template>
                  <span v-else class="muted">no document yet</span>
                </td>
                <td v-if="line.status === 'trashed'">
                  <TimeOf :at="line.restore_by" />
                  <KeyButton v-if="!isPersonals(line)" alike small :unavailable="shut ?? makingOf(line.id)" @press="restore(line)">Restore<span class="hidden">{{ ` ${visible(line.title)}` }}</span></KeyButton>
                </td>
                <td v-else><TimeOf :at="line.added_at" /></td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState v-else-if="isTrash && !filters.text && !filters.type && !filters.tags && !filters.level" title="Nothing of the library is in the trash" />
        <EmptyState v-else-if="!begins" title="No file fits all of this">
          <span>Try part of its title, its own file name, or where it came from.</span>
        </EmptyState>
        <div v-if="rows.length > limit" class="row">
          <KeyButton act="showMore" @press="limit += PAGE">More files ({{ number(rows.length - limit) }})</KeyButton>
        </div>
        <p v-if="found.more" class="small waits">There are more files than one page takes: the list has the {{ files.length.toLocaleString('en-US') }} that changed last. <TypedCommand :command="`--tenant ${level} docs library-list --title PART`" /> finds the others.</p>
        <p class="muted small">
          <template v-if="inTenant && theirs">Personal’s files are read-only inside a tenant; a document here shows one with <code>![[personal:its title]]</code>.</template>
          <template v-else>A document shows a file with <code>![[its title]]</code>. The file is kept once, however many show it.</template>
        </p>
      </div>
    </div>
    <p v-else-if="!failure" class="muted">Asking for the files of {{ name }}…</p>
  </section>
</template>
