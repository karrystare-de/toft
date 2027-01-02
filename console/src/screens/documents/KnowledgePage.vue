<script setup lang="ts">
// Screen 9: a level's documents, and personal's read-only beside them, by filters and a sort; the
// trash; and the way to a new one.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow, { type Choice } from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import FiltersPlace from '../../components/FiltersPlace.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageFilters from '../../components/PageFilters.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { choicesFrom } from '../../counts'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { usePoll } from '../../poll'
import { inWords, number, visible } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import { countIn, scopeOf } from '../artifacts/filters'
import ManyBar from '../artifacts/ManyBar.vue'
import { askCounts } from '../artifacts/ready'
import { useSaved } from '../artifacts/saved'
import SavedViews from '../artifacts/SavedViews.vue'
import type { ArtifactCount } from '../artifacts/shapes'
import TagChips from '../artifacts/TagChips.vue'
import { useTags } from '../artifacts/tags'
import TagsCell from '../artifacts/TagsCell.vue'
import { type Row, useTicks } from '../artifacts/ticks'
import { useDocumentChanges } from './changes'
import KnowledgeTexts from './KnowledgeTexts.vue'
import NewDocument from './NewDocument.vue'
import { type Found, type Line, titleOf } from './shapes'
import UsedCard from './UsedCard.vue'
import { DAILY, FILTERS, filtersOf, PICKED, shows, viewOf, whyNoView } from './views'
import { useDocumentWords } from './words'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')
const words = useDocumentWords(props.level)

const { filters: picked, pick, clear, one, typing } = useFilters([...PICKED, 'sort'] as const, ['title'])
/** A kind that is picked is the one that shows, whether it is left out of the others or not. */
const filters = computed(() => ({ ...picked.value, without_kind: picked.value.kind ? '' : picked.value.without_kind }))
const toggleDaily = () => void pick(filters.value.without_kind ? { without_kind: '' } : { kind: '', without_kind: DAILY })
const filtered = computed(() => FILTERS.some((filter) => filters.value[filter]))
const narrowed = computed(() => FILTERS.some((filter) => filter !== 'level' && filters.value[filter]))
const isTrash = computed(() => filters.value.status === 'trashed')
/** Whether what is typed is looked for in texts too: by one letter nearly all of them would have it. */
const isWord = computed(() => (filters.value.title.match(/[\p{L}\p{N}]/gu)?.length ?? 0) > 1)
const inTexts = computed(() => isWord.value && !isTrash.value)
/** Whether anything but the status narrows the list. */
const isPicky = computed(() => FILTERS.some((filter) => filter !== 'status' && filters.value[filter]))
const text = typing('title')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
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
const DOCUMENTS = { type: 'document', level: 'all' }
/** What the counts can answer: those of the trash, and of a title, are not theirs. */
const counted = computed(() => !filters.value.status && !filters.value.title)
const narrow = computed(() => ({ ...DOCUMENTS, kind: filters.value.kind, without_kind: filters.value.without_kind, stage: filters.value.stage, tags: filters.value.tags, level: filters.value.level || 'all' }))
usePoll({
  ask: async (signal) => (counted.value ? await askCounts(props.level, narrow.value, signal) : []),
  got: (answer) => { counts.value = answer },
  every: () => 30_000,
  key: () => JSON.stringify([counted.value, narrow.value]),
})
const { now: count } = usePoll({
  ask: (signal) => askCounts(props.level, DOCUMENTS, signal),
  got: (answer) => { whole.value = answer },
  every: () => 30_000,
})
const saved = useSaved(props.level, false) // the trash is a list of its own here
const byTheirTitle = () => (loading.value ? null : rows.value.map(({ id }) => id))
const total = computed(() => (counts.value.length ? countIn(counts.value, 'total') : null))
const scope = computed(() => scopeOf('document', whole.value, name.value, inTenant.value))

/** The values of a filter, each with how many it leaves; with no counts, those there may be. */
function choices(filter: 'kind' | 'stage' | 'level', all: string[], label?: (value: string) => string): Choice[] {
  const some = counts.value.flatMap(({ filter: of, value, artifacts }) => (of === filter && value !== null ? [{ value, count: artifacts }] : []))
  const picked = filters.value[filter]
  if (!counted.value || !counts.value.length) return choicesFrom(picked, all.map((value) => ({ value, count: 0 })), { order: all, label }).map((choice) => ({ ...choice, count: undefined }))
  return choicesFrom(picked, some, { order: all, label, total: picked ? null : total.value })
}
const kinds = computed(() => choices('kind', words.value.kinds.map((each) => each.name)))
const stages = computed(() => choices('stage', words.value.kinds.find((each) => each.name === 'idea')?.fields.find((field) => field.name === 'stage')?.choices.filter((each) => each !== 'archived') ?? [], inWords))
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

/** Why one can't be ticked. What waits in the trash is brought back one by one. */
const fixed = (line: Line): string | null =>
  (line.level === 'personal' && inTenant.value ? `Personal’s is read-only in ${name.value}` : notActive(props.level))
const asRow = (line: Line): Row => ({ id: line.id, type: 'document', name: titleOf(line), kind: line.kind, status: line.status, stage: line.state, tags: line.tags, mark: line.mark })
const tickable = computed(() => (isTrash.value ? [] : rows.value.filter((line) => !fixed(line)).map(asRow)))
const ticks = useTicks(() => tickable.value, () => JSON.stringify({ ...filters.value, sort: null }))

const making = ref(false)
const lookAgain = () => Promise.all([now(), count()])
const { changeOf, makingOf } = useDocumentChanges(() => props.level, lookAgain)
const restore = (line: Line) => changeOf(line.id, ['restore'], () => ({ text: `“${line.title}” is back (docs.restore).`, back: ['delete'], left: { status: 'active' } }))
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Knowledge base</PageTitle>
        <div class="muted">{{ scope }}</div>
      </div>
      <KeyButton act="add" look="main" :unavailable="notActive(level)" @press="making = true"><ShapeIcon shape="plus" />New document</KeyButton>
    </div>
    <NewDocument v-if="making" :level="level" :kinds="words.kinds" :kind="filters.kind" @cancel="making = false" />
    <SavedViews
      of="knowledge" :level="level" :saved="saved" :takes="(view) => !!filtersOf(view, level)" :shows="(view) => shows(filters, view, level)"
      :view-now="() => viewOf(filters)" :why-not="whyNoView(filters)" @pick="(view) => pick(filtersOf(view, level) ?? {})"
    />
    <div class="with-aside">
      <PageFilters :on="[filters.kind, filters.without_kind, filters.stage, filters.level, filters.tags]">
        <ChoiceRow v-model="kind" name="Kind" act="kind" :choices="kinds" />
        <div><KeyButton alike look="chip" small :on="!!filters.without_kind" @press="toggleDaily">Without daily logs</KeyButton></div>
        <ChoiceRow v-model="stage" name="Stage" act="stage" :choices="stages" />
        <ChoiceRow v-if="inTenant" v-model="ofLevel" name="Level" act="level" :choices="levels" />
        <TagChips :tags="tags" />
      </PageFilters>
      <div class="stack grow">
        <div class="row">
          <label class="field grow">
            <ShapeIcon shape="search" />
            <input ref="textBox" v-model="text" type="search" aria-label="Filter documents" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Filter by title or text">
            <KeyHint act="filter" />
          </label>
          <FiltersPlace />
          <span v-if="!loading" class="muted small" data-rest>{{ number(rows.length) }}{{ total === null ? '' : ` of ${number(total)}` }} {{ inTexts ? 'by title' : 'shown' }}</span>
          <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear filters</KeyButton>
        </div>
        <ChoiceRow v-model="status" name="Status" act="status" :choices="STATUSES" chips />
        <div v-if="rows.length" class="scroll">
          <table class="documents" aria-label="Documents">
            <thead>
              <tr>
                <th v-if="!isTrash" scope="col" class="tick"><input type="checkbox" :data-del="ticks.chosen.value.length ? 'row' : undefined" :checked="ticks.isAll.value" :disabled="!tickable.length" aria-label="Select every document shown" @change="ticks.toggleAll()"></th>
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
              <tr v-for="line in rows" :key="line.id" :data-row="line.id" :data-del="ticks.has(line.id) ? 'row' : undefined">
                <td v-if="!isTrash" class="tick"><input type="checkbox" :checked="ticks.has(line.id)" :disabled="!!fixed(line)" :title="fixed(line) ?? undefined" :aria-label="`Select ${visible(titleOf(line))}`" @change="ticks.toggle(asRow(line))"></td>
                <td>
                  <div class="named">
                    <LevelDot :personal="line.level === 'personal'" />
                    <RouterLink class="strong" :title="line.title.length > 60 ? visible(titleOf(line)) : undefined" :to="openIn(level, { ...line, type: 'document' })">{{ visible(titleOf(line)) }}</RouterLink>
                    <StatusPill v-if="line.status !== 'active' && line.status !== 'trashed'" :status="line.status" />
                  </div>
                </td>
                <td>{{ visible(line.kind) }}</td>
                <td><StagePill v-if="line.state" :stage="line.state" /></td>
                <td><TagsCell :tags="line.tags" /></td>
                <td>{{ number(line.links) }}</td>
                <td v-if="isTrash">
                  <TimeOf class="muted" :at="line.restore_by" />
                  <KeyButton v-if="!(inTenant && line.level === 'personal')" alike small :unavailable="notActive(level) ?? makingOf(line.id)" @press="restore(line)">Restore <span class="hidden">{{ visible(line.title) }}</span></KeyButton>
                </td>
                <td v-else><TimeOf class="muted" :at="line.updated" /></td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState v-else-if="!loading && !failure && isTrash && isPicky" title="Nothing in the trash matches these filters">
          <span>Clear them to see all that waits there.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure && isTrash" title="Nothing is in the trash">
          <span>A document that is deleted waits here for 30 days, with its text and every version.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure && narrowed && !inTexts" title="No documents match these filters">
          <span>Clear them, or look at other statuses: archived ones are left out until then.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure && !narrowed" :title="`No documents in ${name} yet`">
          <span>
            Notes, decisions, runbooks: what you write down lands here. New document makes the first, or
            <TypedCommand :command="`--tenant ${level} docs new TITLE`" />.
          </span>
        </EmptyState>
        <p v-else-if="loading && !failure" class="muted">Asking for the documents of {{ name }}…</p>
        <div v-if="more && rows.length" class="row">
          <KeyButton v-if="!full" act="showMore" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More documents</KeyButton>
          <span v-else class="muted">The list stops at {{ MOST }}: a filter finds the others.</span>
        </div>
        <ManyBar :level="level" :ticks="ticks" noun="document" :then="lookAgain" />
        <KnowledgeTexts v-if="inTexts" :level="level" :filters="filters" :above="byTheirTitle" :is-more-above="more && !full" />
        <p v-if="filters.title && !isWord && !isTrash" class="muted small">What stands in a text is looked for from two letters on: this finds titles.</p>
        <p v-if="isTrash && isWord" class="muted small">What stands in a text is not looked for in the trash: only titles are.</p>
        <p v-if="isTrash" class="muted small">A document goes for good 30 days after it was deleted, the next time the console starts or <TypedCommand :command="`--tenant ${level} docs gc`" /> runs.</p>
        <p v-else-if="inTenant" class="muted small">Personal documents are read-only inside a tenant.</p>
      </div>
      <UsedCard :level="level" />
    </div>
  </section>
</template>
