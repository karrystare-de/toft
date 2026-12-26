<script setup lang="ts">
// Screen 4: what Ctrl+K finds, on a page of its own: every match with where it was found, filters,
// and the operations that match too.
import { computed, onMounted, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useAsked } from '../../behind'
import ChoiceRow, { type Choice } from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import MarkedText from '../../components/MarkedText.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import { choicesFrom } from '../../counts'
import { useFilters } from '../../filters'
import { screensLike } from '../../goto'
import { useFilterKey } from '../../keys'
import { labelOf, pageIn } from '../../levels'
import { marked, piecesOf, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import { tagsOf } from '../artifacts/filters'
import type { Hit, Hits } from '../artifacts/shapes'
import TagChips from '../artifacts/TagChips.vue'
import { useTags } from '../artifacts/tags'
import { useWords } from '../artifacts/words'
import { askOperations, lookedFor, matching, onlyOperations, type Operation } from './operations'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const NARROW = ['type', 'kind', 'tags', 'level', 'stage', 'since', 'unsorted'] as const
const { filters, pick, one, typing } = useFilters([...NARROW, 'sort'] as const, ['text'])
const text = typing('text')
const [type, kind, ofLevel, stage, since, sort] = [one('type'), one('kind'), one('level'), one('stage'), one('since'), one('sort')]
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
onMounted(() => { if (!filters.value.text) textBox.value?.focus() })

const only = computed(() => onlyOperations(filters.value.text))
const looked = computed(() => lookedFor(filters.value.text))
const words = computed(() => wordsOf(looked.value))
const filtered = computed(() => NARROW.some((filter) => filters.value[filter]))
const clear = () => void pick({ type: '', kind: '', tags: '', level: '', stage: '', since: '', unsorted: '' })
const toggleUnsorted = () => void pick({ unsorted: filters.value.unsorted ? '' : 'true' })

const MOST = 200 // results on the page
type Shown = Hits & { of: string }
const NONE: Shown = { artifacts: [], more: false, of: '' }
const found = shallowRef<Shown>(NONE)
useKept('results', found)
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
const { failure } = usePoll<Shown>({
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
useAsked({ behind: () => waiting.value, failure: () => failure.value })
const results = computed(() => {
  const hits = [...found.value.artifacts]
  return filters.value.sort === 'newest' ? hits.sort((a, b) => b.updated_at.localeCompare(a.updated_at)) : hits
})
const counted = (of: (hit: Hit) => string[]) => {
  const by = new Map<string, number>()
  for (const hit of all.value.artifacts) for (const value of of(hit)) by.set(value, (by.get(value) ?? 0) + 1)
  return [...by].map(([value, count]) => ({ value, count })).sort((a, b) => b.count - a.count)
}
const some = (value: string | null) => (value ? [value] : [])
const levelName = (value: string) => (value === 'personal' ? 'Personal' : name.value)
const total = computed(() => all.value.artifacts.length)
const menus = useWords(props.level)
const facets = computed(() => [
  { name: 'Type', act: 'type' as const, model: type, choices: choicesFrom(type.value, counted((hit) => some(hit.type)), { total: total.value }) },
  { name: 'Kind', act: 'kind' as const, model: kind, choices: choicesFrom(kind.value, counted((hit) => some(hit.kind)), { total: total.value }) },
  { name: 'Level', act: 'level' as const, model: ofLevel, choices: choicesFrom(ofLevel.value, counted((hit) => [hit.level]), { label: levelName, order: ['tenant', 'personal'], total: total.value }) },
  { name: 'Stage', act: 'stage' as const, model: stage, choices: choicesFrom(stage.value, counted((hit) => some(hit.stage)), { order: menus.value.stages, total: total.value }) },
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
  const { length } = results.value
  const shown = found.value.more ? `The best ${length}` : all.value.more ? String(length) : `${length} of ${total.value}`
  return `${shown} results at ${name.value}${inPersonal} · ${operationsSaid}`
})
const isName = (hit: Hit, text: string) => text === hit.name || `personal:${text}` === hit.name
const under = (hit: Hit) => {
  const pieces = piecesOf(hit.snippet)
  return isName(hit, pieces.map((piece) => piece.text).join('')) ? [] : pieces
}
</script>

<template>
  <section class="page">
    <div>
      <div class="crumbs">{{ name }} / Home</div>
      <h1>Search and commands</h1>
    </div>
    <label class="field big">
      <ShapeIcon shape="search" />
      <input ref="textBox" v-model="text" type="search" aria-label="Search everything" maxlength="500" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="Search names, descriptions, tags and the text of documents; start with > for operations only">
      <KeyHint act="filter" />
    </label>
    <div class="muted small" role="status">{{ said }}</div>
    <div class="with-aside">
      <aside v-if="!only && looked" aria-label="Filters">
        <ChoiceRow v-for="facet in facets" :key="facet.name" v-model="facet.model.value" :name="facet.name" :act="facet.act" :choices="facet.choices" />
        <TagChips :tags="tags" />
        <ChoiceRow v-model="since" name="Changed" act="when" :choices="CHANGED" />
        <div><KeyButton alike look="chip" small :on="!!filters.unsorted" @press="toggleUnsorted">Unsorted</KeyButton></div>
        <div v-if="filtered"><KeyButton act="clearFilters" small @press="clear">Clear filters</KeyButton></div>
        <p v-if="all.more" class="muted small">Counted in the best {{ all.artifacts.length }}.</p>
      </aside>
      <div class="stack grow">
        <p v-if="only" class="muted">Operations only, because the search starts with “&gt;”.</p>
        <template v-else-if="looked">
          <div class="row">
            <h2 class="grow">Results</h2>
            <ChoiceRow v-model="sort" name="Sort" act="sort" :choices="SORTS" chips />
          </div>
          <article v-for="hit in results" :key="hit.id" :data-row="hit.id" class="card result" :class="{ stale: waiting }">
            <div class="row tight">
              <RouterLink class="result-name" :to="openIn(props.level, hit)"><MarkedText :pieces="marked(hit.name, words)" /></RouterLink>
              <span class="pill is-quiet">{{ visible(hit.kind ?? hit.type) }}</span>
              <StagePill v-if="hit.stage" :stage="hit.stage" />
              <span v-if="hit.status !== 'active'" class="pill" :class="`is-${hit.status}`">{{ visible(hit.status) }}</span>
              <span class="result-where muted small" :title="wholeMoment(hit.updated_at)">
                <LevelDot :personal="hit.read_only || props.level === 'personal'" :read-only="hit.read_only" />{{ levelName(hit.level) }} · {{ ago(hit.updated_at) }}
              </span>
            </div>
            <div v-if="under(hit).length" class="snippet"><MarkedText :pieces="under(hit)" /></div>
          </article>
          <EmptyState v-if="!waiting && !failure && !results.length" :title="filtered && all.artifacts.length ? 'Nothing matches with these filters' : `Nothing at ${name} contains “${visible(looked)}”`">
            <span>{{ filtered && all.artifacts.length ? 'Clear them to see what matches without.' : 'Try part of a name, a tag, a word of a document, or another level.' }}</span>
          </EmptyState>
          <p v-if="found.more && !waiting" class="muted" data-rest>The best {{ results.length }} are shown: another word, or a filter, narrows them.</p>
        </template>
        <EmptyState v-else title="Search what this level keeps">
          <span>Names, descriptions, tags and the text of documents are searched, by the start of a word or any part of a name. Every operation is beside it: pick one to open its form.</span>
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
