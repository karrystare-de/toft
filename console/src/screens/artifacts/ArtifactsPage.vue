<script setup lang="ts">
// Screen 29: a level's artifacts, and personal's read-only beside them, by filters, columns and a
// sort, which a saved view keeps by name.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import StatusPill from '../../components/StatusPill.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { useKey } from '../../keys'
import { labelOf, pageIn, withQuery } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { choicesOf, countIn, DATES, FACETS, questionOf, tagsOf } from './filters'
import { askCounts, BROKEN } from './ready'
import SavedViews from './SavedViews.vue'
import type { ArtifactCount, Found, Line } from './shapes'
import TagChips from './TagChips.vue'
import { useTags } from './tags'
import { COLUMNS, columnsOf, FILTERS } from './views'
import { useWords } from './words'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')

const { filters, pick, clear, one, typing } = useFilters([...FILTERS, 'sort', 'columns'] as const)
const filtered = computed(() => FILTERS.some((filter) => filters.value[filter]))
/** Whether a filter is why nothing shows: a level that holds nothing shows none by itself. */
const narrowed = computed(() => FILTERS.some((filter) => filter !== 'level' && filters.value[filter]))
const chosen = Object.fromEntries(FACETS.map(({ filter }) => [filter, one(filter)]))
const since = one('since')
const text = typing('text')
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())

const { rows, more, failure, loading, loadingMore, full, loadMore } = useSortedList({
  question: () => questionOf(filters.value), // not for other columns
  ask: async (of, limit, signal) => {
    const found = await get<Found>(inLevel(props.level, 'artifacts'), { ...of, limit }, signal)
    return { rows: found.artifacts, more: found.more }
  },
  every: () => 10_000,
})

/** What the list is asked for, but for its order: the counts of the filters. */
const narrow = computed(() => ({ ...questionOf(filters.value), sort: null }))
const counts = shallowRef<ArtifactCount[]>([])
useKept('counts', counts)
/** The whole level's, which the page says over the list whatever its filters. */
const whole = shallowRef<ArtifactCount[]>([])
useKept('whole', whole)
usePoll({
  ask: async (signal) => ({ of: filtered.value, counts: await askCounts(props.level, narrow.value, signal) }),
  got: (answer) => {
    counts.value = answer.counts
    if (!answer.of) whole.value = answer.counts
  },
  every: () => 30_000,
  key: () => JSON.stringify(narrow.value),
})
usePoll({ // without a filter it is the same question
  ask: async (signal) => (filtered.value ? await askCounts(props.level, { level: 'all' }, signal) : null),
  got: (answer) => { if (answer) whole.value = answer },
  every: () => 30_000,
  key: () => filtered.value,
})
const total = computed(() => (counts.value.length ? countIn(counts.value, 'total') : null))
const words = useWords(props.level)
const scope = computed(() => {
  if (!whole.value.length) return `The artifacts of ${name.value}.`
  const says = (n: number, where: string) => `${n} artifact${n === 1 ? '' : 's'} ${where}`
  if (!inTenant.value) return `${says(countIn(whole.value, 'level', 'tenant') + countIn(whole.value, 'level', 'personal'), 'in Personal')}. Every tenant sees them, read-only.`
  const own = says(countIn(whole.value, 'level', 'tenant'), `in ${name.value}`)
  return `${own}, plus ${countIn(whole.value, 'level', 'personal')} from Personal (read-only here).`
})

const tags = useTags(
  () => filters.value.tags,
  () => counts.value.flatMap(({ filter, value }) => (filter === 'tag' && value !== null ? [value] : [])),
  (picked) => pick({ tags: picked }),
)
const toggleBroken = () => void pick({ broken: filters.value.broken ? '' : BROKEN.broken })

const columns = computed(() => columnsOf(filters.value.columns))
const UNSORTED = new Set(['tags', 'links'])
const sort = computed(() => filters.value.sort || '-updated_at')
/** `ascending`, as a reader of the page hears it; undefined for a column it is not sorted by. */
const sorted = (column: string) =>
  sort.value === column ? 'ascending' : sort.value === `-${column}` ? 'descending' : undefined
function sortBy(column: string): void {
  const first = column.endsWith('_at') ? `-${column}` : column // a date: the newest first
  const other = first.startsWith('-') ? column : `-${column}`
  const next = sort.value === first ? other : first
  void pick({ sort: next === '-updated_at' ? '' : next })
}
const choosing = ref(false)
function toggleColumn(column: string): void {
  const all = Object.keys(COLUMNS)
  const now = columns.value.includes(column)
    ? columns.value.filter((on) => on !== column)
    : all.filter((each) => each === column || columns.value.includes(each))
  if (now.length) void pick({ columns: now.join(',') }, 'replace')
}
const HEADS: [string, string][] = [['name', 'Name']]
const heads = computed(() => [...HEADS, ...columns.value.map((column): [string, string] => [column, COLUMNS[column] ?? column])])
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Artifacts</h1>
        <div class="muted">{{ scope }}</div>
      </div>
      <RouterLink class="button" title="Doctor is not built yet: this lists the artifacts that have one" :to="withQuery(pageIn(level, 'artifacts'), BROKEN)">Broken links in Doctor</RouterLink>
    </div>
    <SavedViews :level="level" :filters="filters" :whole="whole" />
    <div class="with-aside">
      <aside aria-label="Filters">
        <ChoiceRow
          v-for="{ filter, name: called, keys } in FACETS" :key="filter" v-model="chosen[filter]!.value"
          :name="called" :keys="keys" :choices="choicesOf(filter, filters[filter], counts, words.stages, name)"
        />
        <TagChips :tags="tags" />
        <div><KeyButton keys="Alt+B" look="chip" small :on="!!filters.broken" @press="toggleBroken">With a broken link</KeyButton></div>
      </aside>
      <div class="stack grow">
        <div class="row">
          <label class="field grow">
            <ShapeIcon shape="search" />
            <input ref="textBox" v-model="text" type="search" aria-label="Filter artifacts" maxlength="500" placeholder="Filter by name, description or tag">
            <KeyHint keys="Alt+Q" />
          </label>
          <ChoiceRow v-model="since" name="Updated" keys="Alt+W" :choices="DATES" chips />
          <span v-if="total !== null && !loading" class="muted small">{{ rows.length }} of {{ total }} shown</span>
          <KeyButton keys="Alt+O" :on="choosing" @press="choosing = !choosing">Columns</KeyButton>
          <KeyButton v-if="filtered" keys="Alt+X" @press="clear">Clear filters</KeyButton>
        </div>
        <div v-if="choosing" class="row" role="group" aria-label="Columns to show">
          <label v-for="(label, column) in COLUMNS" :key="column" class="check">
            <input type="checkbox" :checked="columns.includes(column)" @change="toggleColumn(column)">{{ label }}
          </label>
        </div>
        <div v-if="rows.length" class="scroll">
          <table class="artifacts">
            <thead>
              <tr>
                <th v-for="[column, label] in heads" :key="column" scope="col" :class="`col-${column}`" :aria-sort="sorted(column)">
                  <template v-if="UNSORTED.has(column)">{{ label }}</template>
                  <KeyButton v-else alike look="head" @press="sortBy(column)">
                    {{ label }}<span v-if="sorted(column)" aria-hidden="true">{{ sorted(column) === 'ascending' ? '↑' : '↓' }}</span>
                  </KeyButton>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in rows" :key="line.id">
                <td>
                  <div class="named">
                    <LevelDot :personal="line.level === 'personal'" :read-only="line.read_only" />
                    <RouterLink class="strong" :title="line.name.length > 60 ? visible(line.name) : undefined" :to="pageIn(level, 'artifacts', line.id)">{{ visible(line.name) }}</RouterLink>
                    <span v-if="line.broken" class="pill is-failed">broken link</span>
                  </div>
                </td>
                <td v-for="column in columns" :key="column">
                  <template v-if="column === 'stage'"><StagePill v-if="line.stage" :stage="line.stage" /></template>
                  <template v-else-if="column === 'status'"><StatusPill :status="line.status" /></template>
                  <div v-else-if="column === 'tags'" class="row tight">
                    <span v-for="tag in tagsOf(line.tags).slice(0, 3)" :key="tag" class="tag">#{{ visible(tag) }}</span>
                    <span v-if="tagsOf(line.tags).length > 3" class="muted small" :title="visible(line.tags)">+{{ tagsOf(line.tags).length - 3 }}</span>
                  </div>
                  <span v-else-if="column === 'updated_at' || column === 'created_at'" class="muted" :title="wholeMoment(line[column])">{{ ago(line[column]) }}</span>
                  <template v-else>{{ visible(String(line[column as keyof Line] ?? '')) || '–' }}</template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState v-else-if="!loading && !failure && narrowed" title="No artifacts match these filters">
          <span>Clear them, or look at every status: archived and superseded ones are left out until then.</span>
        </EmptyState>
        <EmptyState v-else-if="!loading && !failure" :title="`No artifacts in ${name} yet`">
          <span>
            Anything toft keeps for you lands here: a scope, a lake, a project, a profile, a runtime. Make one with Ctrl+K, or
            <TypedCommand :command="`--tenant ${level} storage create NAME --kind folder`" />.
          </span>
          <RouterLink class="button main" :to="pageIn(level, 'commands', 'storage.create')">Create a scope</RouterLink>
        </EmptyState>
        <p v-else-if="loading && !failure" class="muted">Asking for the artifacts of {{ name }}…</p>
        <div v-if="more && rows.length" class="row">
          <KeyButton v-if="!full" keys="Alt+M" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More artifacts</KeyButton>
          <span v-else class="muted">The list stops at {{ MOST }}: a filter finds the others.</span>
        </div>
        <p class="muted small">
          Archived and superseded artifacts show when their status is picked. Personal artifacts are
          read-only inside a tenant.
        </p>
      </div>
    </div>
  </section>
</template>
