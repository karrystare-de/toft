<script setup lang="ts">
// Screen 9: a level's documents, and personal's read-only beside them, by filters and a sort; the
// trash; and the way to a new one.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow, { type Choice } from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import StatusPill from '../../components/StatusPill.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { choicesFrom } from '../../counts'
import { useFilters } from '../../filters'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { countIn } from '../artifacts/filters'
import { askCounts } from '../artifacts/ready'
import type { ArtifactCount } from '../artifacts/shapes'
import TagChips from '../artifacts/TagChips.vue'
import { useTags } from '../artifacts/tags'
import { useDocumentChanges } from './changes'
import NewDocument from './NewDocument.vue'
import { type Found, type Line, titleOf } from './shapes'
import { useDocumentWords } from './words'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')
const words = useDocumentWords(props.level)

const FILTERS = ['title', 'kind', 'stage', 'level', 'status', 'tags'] as const
const { filters, pick, clear, one, typing } = useFilters([...FILTERS, 'sort'] as const)
const filtered = computed(() => FILTERS.some((filter) => filters.value[filter]))
const narrowed = computed(() => FILTERS.some((filter) => filter !== 'level' && filters.value[filter]))
const isTrash = computed(() => filters.value.status === 'trashed')
const text = typing('title')
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())
const [kind, stage, status, ofLevel] = [one('kind'), one('stage'), one('status'), one('level')]

const { rows, more, failure, now, loading, loadingMore, full, loadMore } = useSortedList({
  question: () => filters.value,
  ask: async (of, limit, signal) => {
    const found = await get<Found>(inLevel(props.level, 'documents'), { ...of, limit }, signal)
    return { rows: found.documents, more: found.more }
  },
  every: () => 10_000,
})

/** How many active ones each filter would leave; and of the whole level, for the line above. */
const counts = shallowRef<ArtifactCount[]>([])
useKept('counts', counts)
const whole = shallowRef<ArtifactCount[]>([])
useKept('whole', whole)
const recent = shallowRef<Line[]>([])
useKept('recent', recent)
const DOCUMENTS = { type: 'document', level: 'all' }
/** What the counts can answer: those of the trash, and of a title, are not theirs. */
const counted = computed(() => !filters.value.status && !filters.value.title)
const narrow = computed(() => ({ ...DOCUMENTS, kind: filters.value.kind, stage: filters.value.stage, tags: filters.value.tags, level: filters.value.level || 'all' }))
usePoll({
  ask: async (signal) => (counted.value ? await askCounts(props.level, narrow.value, signal) : []),
  got: (answer) => { counts.value = answer },
  every: () => 30_000,
  key: () => JSON.stringify([counted.value, narrow.value]),
})
const { now: count } = usePoll({
  ask: async (signal) => ({
    whole: await askCounts(props.level, DOCUMENTS, signal),
    recent: (await get<Found>(inLevel(props.level, 'documents'), { limit: 5 }, signal)).documents,
  }),
  got: (answer) => { ({ whole: whole.value, recent: recent.value } = answer) },
  every: () => 30_000,
})
const total = computed(() => (counts.value.length ? countIn(counts.value, 'total') : null))
const scope = computed(() => {
  if (!whole.value.length) return `The documents of ${name.value}.`
  const says = (n: number, where: string) => `${n} document${n === 1 ? '' : 's'} ${where}`
  const [own, personal] = [countIn(whole.value, 'level', 'tenant'), countIn(whole.value, 'level', 'personal')]
  if (!inTenant.value) return `${says(own + personal, 'in Personal')}. Every tenant sees them, read-only.`
  return `${says(own, `in ${name.value}`)}, plus ${personal} from Personal (read-only here).`
})

/** The values of a filter, each with how many it leaves; with no counts, those there may be. */
function choices(filter: 'kind' | 'stage' | 'level', all: string[], label?: (value: string) => string): Choice[] {
  const some = counts.value.flatMap(({ filter: of, value, artifacts }) => (of === filter && value !== null ? [{ value, count: artifacts }] : []))
  const picked = filters.value[filter]
  if (!counted.value || !counts.value.length) return choicesFrom(picked, all.map((value) => ({ value, count: 0 })), { order: all, label }).map((choice) => ({ ...choice, count: undefined }))
  return choicesFrom(picked, some, { order: all, label, total: picked ? null : total.value })
}
const kinds = computed(() => choices('kind', words.value.kinds.map((each) => each.name)))
const stages = computed(() => choices('stage', words.value.kinds.find((each) => each.name === 'idea')?.fields.find((field) => field.name === 'stage')?.choices.filter((each) => each !== 'archived') ?? []))
const levels = computed(() => choices('level', ['tenant', 'personal'], (value) => (value === 'personal' ? 'Personal' : name.value)))
const STATUSES: Choice[] = [
  { value: '', label: 'In use' }, { value: 'archived', label: 'Archived' }, { value: 'superseded', label: 'Superseded' },
  { value: 'all', label: 'All of these' }, { value: 'trashed', label: 'In the trash' },
]
const tags = useTags(
  () => filters.value.tags,
  () => counts.value.flatMap(({ filter, value }) => (filter === 'tag' && value !== null ? [value] : [])),
  (picked) => pick({ tags: picked }),
)

const byTitle = computed(() => filters.value.sort === 'title')
const sortBy = (sort: string) => void pick({ sort })

const making = ref(false)
const { change, making: changing } = useDocumentChanges(() => props.level, () => Promise.all([now(), count()]))
const restore = (line: Line) => change(line.id, ['restore'], () => ({ text: `“${line.title}” is back (docs.restore).`, back: ['delete'] }))
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Knowledge base</h1>
        <div class="muted">{{ scope }}</div>
      </div>
      <KeyButton keys="Alt+N" look="main" :unavailable="notActive(level)" @press="making = true"><ShapeIcon shape="plus" />New document</KeyButton>
    </div>
    <NewDocument v-if="making" :level="level" :kinds="words.kinds" :kind="filters.kind" @cancel="making = false" />
    <div class="with-aside">
      <aside aria-label="Filters">
        <ChoiceRow v-model="kind" name="Kind" keys="Alt+K" :choices="kinds" />
        <ChoiceRow v-model="stage" name="Stage" keys="Alt+S" :choices="stages" />
        <ChoiceRow v-if="inTenant" v-model="ofLevel" name="Level" keys="Alt+L" :choices="levels" />
        <TagChips :tags="tags" />
      </aside>
      <div class="stack grow">
        <div class="row">
          <label class="field grow">
            <ShapeIcon shape="search" />
            <input ref="textBox" v-model="text" type="search" aria-label="Filter documents" maxlength="200" placeholder="Filter by title">
            <KeyHint keys="Alt+Q" />
          </label>
          <span v-if="!loading" class="muted small">{{ rows.length }}{{ total === null ? '' : ` of ${total}` }} shown</span>
          <KeyButton v-if="filtered" keys="Alt+X" @press="clear">Clear filters</KeyButton>
        </div>
        <ChoiceRow v-model="status" name="Status" keys="Alt+U" :choices="STATUSES" chips />
        <div v-if="rows.length" class="scroll">
          <table class="documents">
            <thead>
              <tr>
                <th scope="col" class="col-title" :aria-sort="byTitle ? 'ascending' : undefined"><KeyButton alike look="head" @press="sortBy('title')">Title<span v-if="byTitle" aria-hidden="true">↑</span></KeyButton></th>
                <th scope="col" class="col-kind">Kind</th>
                <th scope="col" class="col-state">Stage or status</th>
                <th scope="col" class="col-tags">Tags</th>
                <th scope="col" class="col-links">Links</th>
                <th v-if="isTrash" scope="col" class="col-updated">Goes for good</th>
                <th v-else scope="col" class="col-updated" :aria-sort="byTitle ? undefined : 'descending'"><KeyButton alike look="head" @press="sortBy('')">Updated<span v-if="!byTitle" aria-hidden="true">↓</span></KeyButton></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in rows" :key="line.id">
                <td>
                  <div class="named">
                    <LevelDot :personal="line.level === 'personal'" :read-only="inTenant && line.level === 'personal'" />
                    <RouterLink class="strong" :title="line.title.length > 60 ? visible(titleOf(line)) : undefined" :to="pageIn(level, 'documents', line.id)">{{ visible(titleOf(line)) }}</RouterLink>
                    <StatusPill v-if="line.status !== 'active' && line.status !== 'trashed'" :status="line.status" />
                  </div>
                </td>
                <td>{{ visible(line.kind) }}</td>
                <td><StagePill v-if="line.state" :stage="line.state" /></td>
                <td>
                  <div class="row tight">
                    <span v-for="tag in line.tags.slice(0, 3)" :key="tag" class="tag">#{{ visible(tag) }}</span>
                    <span v-if="line.tags.length > 3" class="muted small" :title="visible(line.tags.join(', '))">+{{ line.tags.length - 3 }}</span>
                  </div>
                </td>
                <td>{{ line.links }}</td>
                <td v-if="isTrash">
                  <span class="muted" :title="wholeMoment(line.restore_by)">{{ wholeMoment(line.restore_by).slice(0, 10) }}</span>
                  <KeyButton v-if="!(inTenant && line.level === 'personal')" alike small :unavailable="notActive(level) ?? changing" @press="restore(line)">Restore<span class="hidden"> {{ visible(line.title) }}</span></KeyButton>
                </td>
                <td v-else><span class="muted" :title="wholeMoment(line.updated)">{{ ago(line.updated) }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState v-else-if="!loading && !failure && isTrash" title="Nothing is in the trash">
          <span>A document that is deleted waits here for 30 days, with its text and every version.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure && narrowed" title="No documents match these filters">
          <span>Clear them, or look at other statuses: archived ones are left out until then.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure" :title="`No documents in ${name} yet`">
          <span>
            Notes, decisions, runbooks: what you write down lands here. New document makes the first, or
            <TypedCommand :command="`--tenant ${level} docs new TITLE`" />.
          </span>
        </EmptyState>
        <p v-else-if="loading && !failure" class="muted">Asking for the documents of {{ name }}…</p>
        <div v-if="more && rows.length" class="row">
          <KeyButton v-if="!full" keys="Alt+M" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More documents</KeyButton>
          <span v-else class="muted">The list stops at {{ MOST }}: a filter finds the others.</span>
        </div>
        <p v-if="isTrash" class="muted small">A document goes for good 30 days after it was deleted, the next time the console starts or <TypedCommand :command="`--tenant ${level} docs gc`" /> runs.</p>
        <p v-else-if="inTenant" class="muted small">Personal documents are read-only inside a tenant.</p>
      </div>
      <aside v-if="recent.length" class="activity" aria-label="Recently changed">
        <section class="card">
          <h2>Recently changed</h2>
          <ul class="recent">
            <li v-for="line in recent" :key="line.id">
              <RouterLink :to="pageIn(level, 'documents', line.id)">{{ visible(titleOf(line)) }}</RouterLink>
              <span class="muted small">{{ visible(line.kind) }} · {{ ago(line.updated) }}{{ line.draft ? ' · a draft' : '' }}</span>
            </li>
          </ul>
        </section>
      </aside>
    </div>
  </section>
</template>
