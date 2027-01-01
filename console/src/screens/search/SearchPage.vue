<script setup lang="ts">
// Screen 4: what Ctrl+K finds, on a page of its own: every match with where it was found, filters,
// and the operations that match too. What is said in the SQL of a query, of a task or by a column stands
// under what is called so (`deeper.ts`).
import { computed, onMounted, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useAsked } from '../../behind'
import ChoiceRow, { type Choice } from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import FiltersPlace from '../../components/FiltersPlace.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import MarkedText from '../../components/MarkedText.vue'
import PageFilters from '../../components/PageFilters.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import TimedWords from '../../components/TimedWords.vue'
import WarningList from '../../components/WarningList.vue'
import { choicesFrom } from '../../counts'
import { useFilters } from '../../filters'
import { screensLike } from '../../goto'
import { useFilterKey } from '../../keys'
import { labelOf, pageIn } from '../../levels'
import { marked, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { foundOf } from '../../sought'
import { many, number, visible } from '../../text'
import { when, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { tagsOf } from '../artifacts/filters'
import type { Hits } from '../artifacts/shapes'
import TagChips from '../artifacts/TagChips.vue'
import { useTags } from '../artifacts/tags'
import { useWords } from '../artifacts/words'
import { besidesOf, type DeepHit, FROM, headOf, howFar, inWords, isOnlyName, keyOf, lineOf, nameOf, placeOfHit, tablesAsOf, useClosest, useDeeper, useStanding } from './deeper'
import { askOperations, lookedFor, matching, onlyOperations, type Operation } from './operations'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const { filters, narrowing, pick, one, typing } = useFilters(['type', 'kind', 'tags', 'level', 'stage', 'since', 'unsorted', 'sort'] as const, ['text'])
const text = typing('text')
const [type, kind, ofLevel, stage, since, sort] = [one('type'), one('kind'), one('level'), one('stage'), one('since'), one('sort')]
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
onMounted(() => { if (!filters.value.text) textBox.value?.focus() })

const only = computed(() => onlyOperations(filters.value.text))
const looked = computed(() => lookedFor(filters.value.text))
const words = computed(() => wordsOf(looked.value))
const filtered = computed(() => narrowing.value.length > 0)
/** What is looked for stays: there is nothing here without it. */
const clear = () => void pick(Object.fromEntries(narrowing.value.map((filter) => [filter, ''])))
const toggleUnsorted = () => void pick({ unsorted: filters.value.unsorted ? '' : 'true' })

const MOST = 200 // results on the page
type Shown = Hits & { of: string }
const NONE: Shown = { artifacts: [], more: false, of: '' }
const found = shallowRef<Shown>(NONE)
useKept('results', found)
/** What was looked for as those were found: they show until the next ones come. */
const foundBy = computed(() => (found.value.of ? (JSON.parse(found.value.of) as [string])[0] : ''))
const narrow = computed(() => {
  const { type, kind, tags, level, stage, since, unsorted } = filters.value
  return { type, kind, tags, level, stage, since, unsorted }
})
const ask = async (query: object, signal: AbortSignal): Promise<Hits> =>
  get<Hits>(inLevel(props.level, 'search'), { text: looked.value, limit: MOST, part: true, ...query }, signal)
const wanted = computed(() => (looked.value && !only.value ? JSON.stringify([looked.value, narrow.value]) : ''))
/** What matches without the filters, for the text it is `of`: what the filters count. */
const all = shallowRef<Shown>(NONE)
useKept('all', all)
const { failure, warnings } = usePoll<Shown>({
  ask: async (signal) => {
    const of = wanted.value
    return of ? { ...await ask(narrow.value, signal), of } : NONE
  },
  got: (answer) => {
    found.value = answer
    if (!filtered.value) all.value = { ...answer, of: answer.of && looked.value }
  },
  every: () => null,
  key: () => wanted.value,
})
usePoll<Shown>({ // only for a page that opens with a filter: else it was asked for already
  ask: async (signal) => {
    const of = wanted.value && looked.value
    if (!of || !filtered.value || all.value.of === of) return all.value
    return { ...await ask({}, signal), of }
  },
  got: (answer) => { all.value = answer },
  every: () => null,
  key: () => [wanted.value],
})
const waiting = computed(() => found.value.of !== wanted.value)
/** Whether some place could not be looked into, so that nothing found is not nothing there. */
const isLess = computed(() => warnings.value.length + deeper.failures.value.length > 0)
useAsked({ behind: () => waiting.value, failure: () => failure.value })

// what says it elsewhere: once the names are there, and never above them
const GRACE = 300 // ms for the three to answer, before they show as they come
const asks = (more: object) => (wanted.value && !waiting.value ? { text: looked.value, limit: MOST, ...more } : null)
const deeper = useDeeper(() => props.level, () => asks(narrow.value))
for (const from of FROM) useKept(`deeper ${from}`, deeper.told[from])
const unfiltered = useDeeper(() => props.level, () => (filtered.value ? asks({}) : null))
const { standing } = useStanding(deeper, GRACE)
const isSeeking = computed(() => !!wanted.value && !waiting.value && !FROM.every(deeper.isWhole))
/** `hits` without those that `named` has: found by its name, one is not said again. */
const besideNamed = (hits: readonly DeepHit[], named: readonly DeepHit[]) => {
  const ids = new Set(named.map(keyOf))
  return hits.filter((hit) => !ids.has(keyOf(hit)))
}
const rowsOf = (hits: readonly DeepHit[]) => (filters.value.sort === 'newest'
  ? [...hits].sort((a, b) => (b.updated_at ?? '').localeCompare(a.updated_at ?? '')) : hits).map((hit) => {
  const line = lineOf(hit)
  const under = isOnlyName(hit.name, line) ? [] : line
  return { hit, key: keyOf(hit), to: placeOfHit(props.level, hit, under.length ? foundBy.value : ''), far: howFar(hit), under }
})
const sections = computed(() => [
  { key: 'names', from: 'names', name: 'Results', besides: '', rows: rowsOf(found.value.artifacts) },
  ...standing.value.map((one, place) => ({
    key: `${one.from} ${place}`, from: one.from, name: headOf(one), besides: besidesOf(one, deeper.told.columns.value),
    rows: rowsOf(besideNamed(one.hits, found.value.artifacts)),
  })).filter(({ rows }) => rows.length),
])
const shown = computed(() => sections.value.reduce((sum, { rows }) => sum + rows.length, 0))
/** Whether there are more than show. */
const isMore = computed(() => found.value.more || standing.value.some(({ from }) => deeper.told[from].value.more))

/** What the filters count, each of the three without them. */
const counting = computed(() => (filtered.value ? unfiltered : deeper))
/** Whether it is the first of more, so that a filter may leave others besides. */
const isCut = computed(() => all.value.more || FROM.some((from) => counting.value.isThere(from) && counting.value.told[from].value.more))
const everything = computed<DeepHit[]>(() => {
  const { told, isThere } = counting.value
  return [...all.value.artifacts, ...besideNamed(FROM.flatMap((from) => (isThere(from) ? told[from].value.artifacts : [])), all.value.artifacts)]
})
/** What a filter by tags or by a day leaves out though it holds the words, in words. */
const leftOut = computed(() => {
  const { tags, since, unsorted } = filters.value
  const { length } = everything.value.filter(({ id }) => id === null)
  if (!length || !(tags || since || unsorted)) return ''
  return `${many(length, 'table')} that toft did not write ${length === 1 ? 'has' : 'have'} no tags and no day here, so ${length === 1 ? 'it does' : 'they do'} not show with these filters.`
})
const asOf = computed(() => (deeper.isWhole('columns') && !filters.value.kind && !filters.value.stage && !standing.value.some(({ from }) => from === 'columns') ? tablesAsOf(deeper.told.columns.value) : ''))
const isNothing = computed(() => !!wanted.value && !waiting.value && !failure.value && !isSeeking.value && !shown.value)
const { close } = useClosest(() => props.level, () => (isNothing.value && !everything.value.length ? looked.value : ''))
const counted = (of: (hit: DeepHit) => string[]) => {
  const by = new Map<string, number>()
  for (const hit of everything.value) for (const value of of(hit)) by.set(value, (by.get(value) ?? 0) + 1)
  return [...by].map(([value, count]) => ({ value, count })).sort((a, b) => b.count - a.count)
}
const some = (value: string | null) => (value ? [value] : [])
const levelName = (value: string) => (value === 'personal' ? 'Personal' : name.value)
const total = computed(() => everything.value.length)
const ofAll = computed(() => ({ total: total.value, atLeast: isCut.value }))
const menus = useWords(props.level)
const facets = computed(() => [
  { name: 'Type', act: 'type' as const, model: type, choices: choicesFrom(type.value, counted((hit) => some(hit.type)), ofAll.value) },
  { name: 'Kind', act: 'kind' as const, model: kind, choices: choicesFrom(kind.value, counted((hit) => some(hit.kind)), ofAll.value) },
  { name: 'Level', act: 'level' as const, model: ofLevel, choices: choicesFrom(ofLevel.value, counted((hit) => [hit.level]), { ...ofAll.value, label: levelName, order: ['tenant', 'personal'] }) },
  { name: 'Stage', act: 'stage' as const, model: stage, choices: choicesFrom(stage.value, counted((hit) => some(hit.stage)), { ...ofAll.value, order: menus.value.stages }) },
].filter(({ choices }) => choices.length > 1))
const tags = useTags(
  () => filters.value.tags, () => counted((hit) => tagsOf(hit.tags)).map(({ value }) => value), (picked) => pick({ tags: picked }),
)
const CHANGED: Choice[] = [
  { value: '', label: 'Any time' }, { value: '7d', label: 'Past week' }, { value: '30d', label: 'Past month' },
  { value: '365d', label: 'Past year' },
]
const SORTS: Choice[] = [{ value: '', label: 'Best match' }, { value: 'newest', label: 'Newest' }]

const operations = shallowRef<Operation[]>([])
useKept('operations', operations, true)
usePoll<Operation[]>({
  ask: (signal) => askOperations(props.level, signal),
  got: (answer) => { operations.value = answer },
  every: () => null,
})
const commands = computed(() => (looked.value || only.value ? matching(operations.value, words.value) : []))
const screens = computed(() => Object.values(screensLike(only.value ? '' : looked.value, props.level)).flat())
const said = computed(() => {
  const operationsSaid = `${commands.value.length} operation${commands.value.length === 1 ? '' : 's'}`
  if (only.value) return `${operationsSaid} ${commands.value.length === 1 ? 'matches' : 'match'}`
  if (!looked.value) return `Type to search what ${name.value} keeps.`
  if (waiting.value) return 'Looking…'
  const inPersonal = props.level === 'personal' ? '' : ' (Personal’s are read-only here)'
  const length = isMore.value ? `The best ${number(shown.value)}` : isCut.value ? number(shown.value) : `${number(shown.value)} of ${number(total.value)}`
  const still = isSeeking.value ? ` · still looking in ${inWords(FROM.filter((from) => !deeper.isWhole(from)))}` : ''
  return `${length} results at ${name.value}${inPersonal} · ${operationsSaid}${still}`
})
</script>

<template>
  <section class="page">
    <div>
      <div class="crumbs">{{ name }} / Home</div>
      <PageTitle>Search and commands</PageTitle>
    </div>
    <label class="field big">
      <ShapeIcon shape="search" />
      <input ref="textBox" v-model="text" type="search" aria-label="Search everything" maxlength="500" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="Search names, descriptions, tags, the text of documents, SQL, tasks and columns; start with > for operations only">
      <KeyHint act="filter" />
    </label>
    <div class="row">
      <div class="muted small grow" role="status">{{ said }}</div>
      <FiltersPlace />
    </div>
    <div class="with-aside">
      <PageFilters v-if="!only && looked" :on="narrowing">
        <ChoiceRow v-for="facet in facets" :key="facet.name" v-model="facet.model.value" :name="facet.name" :act="facet.act" :choices="facet.choices" />
        <TagChips :tags="tags" />
        <ChoiceRow v-model="since" name="Changed" act="when" :choices="CHANGED" />
        <div><KeyButton alike look="chip" small :on="!!filters.unsorted" @press="toggleUnsorted">Unsorted</KeyButton></div>
        <div v-if="filtered"><KeyButton act="clearFilters" small @press="clear">Clear filters</KeyButton></div>
        <p v-if="isCut" class="muted small">Counted in the best {{ number(total) }}: a + may leave more.</p>
      </PageFilters>
      <div class="stack grow">
        <p v-if="only" class="muted">Operations only, because the search starts with “&gt;”.</p>
        <template v-else-if="looked">
          <WarningList :warnings="deeper.failures.value" />
          <p v-if="filters.kind || filters.stage" class="muted small">A query, a task and a table have no kind and no stage: none of them shows while one is picked.</p>
          <p v-else-if="leftOut" class="muted small">{{ leftOut }}</p>
          <template v-for="section in sections" :key="section.key">
            <div class="row">
              <h2 class="grow">{{ section.name }}<span v-if="section.besides" class="muted small"> <TimedWords :text="section.besides" /></span></h2>
              <ChoiceRow v-if="section.from === 'names'" v-model="sort" name="Sort" act="sort" :choices="SORTS" chips />
            </div>
            <article v-for="{ hit, key, to, far, under } in section.rows" :key="key" :data-row="key" class="card result" :class="{ stale: waiting }">
              <div class="row tight">
                <RouterLink class="result-name" :to="to" :data-found="foundOf(to)"><MarkedText :pieces="nameOf(hit, words)" /></RouterLink>
                <span class="pill is-quiet">{{ visible(hit.kind ?? hit.type) }}</span>
                <StagePill v-if="hit.stage" :stage="hit.stage" />
                <span v-if="hit.status !== 'active'" class="pill" :class="`is-${hit.status}`">{{ visible(hit.status) }}</span>
                <span v-if="far" class="muted small">{{ far }}</span>
                <span class="result-where muted small" :title="hit.updated_at ? wholeMoment(hit.updated_at) : undefined">
                  <LevelDot :personal="hit.read_only || props.level === 'personal'" said />{{ levelName(hit.level) }}{{ hit.updated_at ? ` · ${when(hit.updated_at)}` : '' }}
                </span>
              </div>
              <div v-if="under.length" class="snippet"><MarkedText :pieces="under" /></div>
            </article>
            <p v-if="section.from === 'names' && !section.rows.length && sections.length > 1 && !warnings.length" class="muted">Nothing is called so, and no document says it.</p>
          </template>
          <EmptyState v-if="isNothing" :title="filtered && everything.length ? 'Nothing matches with these filters' : `Nothing ${isLess ? 'that could be looked into ' : ''}at ${name} contains “${visible(looked)}”`">
            <span>{{ filtered && everything.length ? 'Clear them to see what matches without.' : 'Try part of a name, a tag, a word of a document or of a query’s SQL, or another level.' }}</span>
            <span v-if="close.length">Similar names: <template v-for="(near, at) in close" :key="near.id">{{ at ? ', ' : '' }}<RouterLink :to="placeOfHit(props.level, near)">{{ visible(near.name) }}</RouterLink></template></span>
          </EmptyState>
          <p v-if="asOf" class="muted small"><TimedWords :text="asOf" /></p>
          <p v-if="isMore && !waiting" class="muted" data-rest>The best {{ number(shown) }} are shown: another word, or a filter, narrows them.</p>
        </template>
        <EmptyState v-else title="Search what this level keeps">
          <span>Names, descriptions, tags, the text of documents, the SQL of queries, tasks and the columns of tables are searched, by the start of a word or any part of a name. Every operation is beside it: pick one to open its form.</span>
        </EmptyState>
      </div>
      <aside class="card commands" aria-label="Operations" data-rows="operations">
        <div class="row"><h2 class="grow">Operations</h2><span class="muted small">{{ looked || only ? (commands.length ? `${commands.length} match` : 'none match') : operations.length }}</span></div>
        <RouterLink v-for="command in (looked || only ? commands : operations).slice(0, only ? undefined : 12)" :key="command.name" :data-row="command.name" class="palette-pick" :to="pageIn(props.level, 'commands', command.name)">
          <span class="palette-label"><MarkedText :pieces="marked(command.name, words)" /><span class="palette-under"><MarkedText :pieces="marked(command.help, words)" /></span></span>
        </RouterLink>
        <RouterLink v-for="screen in screens" :key="screen.key" :data-row="screen.key" class="palette-pick" :to="screen.to">
          <span class="palette-label"><MarkedText :pieces="screen.label" /></span><span class="palette-hint">{{ screen.hint }}</span>
        </RouterLink>
        <p class="muted small">Ctrl+K opens the short version of this anywhere. Start with &gt; to see operations only.</p>
      </aside>
    </div>
  </section>
</template>
