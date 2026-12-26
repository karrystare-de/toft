<script setup lang="ts">
// Screen 21: a level's saved queries, and personal's read-only beside them. A search is for names,
// tags and the SQL itself. What is typed for it may be a value out of a query, so it is kept with
// the visit, in the page's memory, and never in the address.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import { useAsked } from '../../behind'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import MarkedText from '../../components/MarkedText.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { changeSaid } from '../../diff'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { piecesOf } from '../../marks'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import TagsCell from '../artifacts/TagsCell.vue'
import { NEW, typedNew, typedOf } from './keeper'
import LastRunCell from './LastRunCell.vue'
import NewQuery from './NewQuery.vue'
import { runsKnown } from './rows'
import type { LastRuns, Library, Line } from './shapes'

const props = defineProps<{ level: string }>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')
const fixed = computed(() => notActive(props.level))

const { filters, pick, clear: clearTag } = useFilters(['tag'] as const)
const tag = computed(() => filters.value.tag)
/** What is asked for; `typed` is it once its reader pauses. */
const text = shallowRef('')
useKept('text', text)
const typed = ref(text.value)
let pause: number | undefined
function askNow(): void {
  clearTimeout(pause)
  text.value = typed.value.trim()
}
watch(typed, () => {
  clearTimeout(pause)
  pause = window.setTimeout(askNow, 300)
})
useAsked({ behind: () => typed.value.trim() !== text.value, now: askNow })
onBeforeUnmount(() => clearTimeout(pause))
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
function clear(): void {
  clearTimeout(pause)
  typed.value = text.value = ''
  if (tag.value) void clearTag()
}

const library = shallowRef<Library | null>(null)
useKept('library', library)
const { rows, more, failure, loading, loadingMore, full, loadMore } = useSortedList({
  question: () => ({ text: text.value, tag: tag.value }),
  ask: async (of, limit, signal) => {
    const found = await get<Library>(inLevel(props.level, 'queries'), { ...of, limit }, signal)
    library.value = found
    return { rows: found.queries, more: found.found > found.queries.length }
  },
  every: () => 10_000,
})
/** Run history is long, and a run is rare beside a look at this page: it is not asked with the list,
 * but as the page opens or is shown again, and after a run of a query's page beside it. */
const runs = shallowRef<LastRuns | null>(null)
useKept('runs', runs)
usePoll({
  ask: (signal) => get<LastRuns>(inLevel(props.level, 'queries', 'last'), {}, signal),
  got: (answer) => { runs.value = answer },
  every: () => null,
  whenShown: true,
  key: () => runsKnown.value,
})
const says = computed(() => {
  const now = library.value
  if (!now) return `The queries of ${name.value}.`
  const own = `${now.own} ${now.own === 1 ? 'query' : 'queries'} of ${name.value}`
  return inTenant.value ? `${own}, and ${now.personal} of Personal’s, read-only here.` : `${own}. Every tenant sees them, read-only.`
})
const isPersonals = (line: Line) => line.name.startsWith('personal:')
const listed = (of: string) => library.value?.drafts.find((draft) => draft.of === of)
// what this page has typed is what counts: the list may be of before it
const hasDraft = (id: string) => {
  const typed = typedOf(props.level, id)
  return typed === undefined ? !!listed(id) : !!typed
}
/** What was typed for a new query, by its name there. */
const newDraft = computed(() => {
  const typed = typedNew(props.level)
  return (typed === undefined ? listed(NEW) : typed) ?? null
})
/** Of queries that the list has no line for: what was typed is with them still. */
const unlisted = computed(() => (library.value?.drafts ?? []).filter(({ of, status }) => of !== NEW && status !== 'active' && hasDraft(of)))

const making = ref(false)
function made(query: string): void {
  making.value = false
  void router.push(pageIn(props.level, 'queries', query))
}
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Queries</h1>
        <div class="muted">{{ says }}</div>
      </div>
      <KeyButton act="add" look="main" :unavailable="fixed" @press="making = true">New query…</KeyButton>
    </div>
    <p v-if="newDraft">What you typed for a new query{{ newDraft.name ? `, ${visible(newDraft.name)},` : '' }} is not saved yet: New query has it.</p>
    <div class="row">
      <label class="field grow">
        <ShapeIcon shape="search" />
        <input ref="textBox" v-model="typed" type="search" aria-label="Search queries" maxlength="500" autocomplete="one-time-code" form="nowhere" placeholder="Search names, tags and the SQL itself: a table, a column, a word">
        <KeyHint act="filter" />
      </label>
      <KeyButton v-if="text || tag" act="clearFilters" @press="clear">Clear</KeyButton>
    </div>
    <div v-if="library?.tags.length" class="row tight" role="group" aria-label="Tags">
      <KeyButton alike look="chip" small :current="!tag" @press="pick({ tag: '' })">All</KeyButton>
      <KeyButton v-for="one in library.tags" :key="one.tag" alike look="chip" small :current="tag === one.tag" @press="pick({ tag: tag === one.tag ? '' : one.tag })">
        <span class="chip-name">{{ visible(one.tag) }}</span><span class="count">{{ one.queries }}</span>
      </KeyButton>
    </div>
    <div v-if="rows.length" class="scroll" :class="{ stale: loading }">
      <table class="queries">
        <thead><tr><th scope="col">Query</th><th scope="col">Engine</th><th scope="col">Last change</th><th scope="col">Last run</th></tr></thead>
        <tbody>
          <tr v-for="line in rows" :key="line.id" :data-row="line.id">
            <td>
              <div class="named">
                <LevelDot :personal="isPersonals(line) || !inTenant" :read-only="isPersonals(line)" />
                <RouterLink class="mono strong" :to="pageIn(level, 'queries', line.name)">{{ visible(line.name) }}</RouterLink>
                <span v-if="hasDraft(line.id)" class="pill is-partial">edited, not saved</span>
                <TagsCell v-if="line.tags.length" :tags="line.tags" />
              </div>
              <div v-if="line.description" class="muted small clamped">{{ visible(line.description) }}</div>
              <code v-if="line.snippet" class="snippet"><MarkedText :pieces="piecesOf(line.snippet)" /></code>
            </td>
            <td>{{ line.engine ?? '–' }}</td>
            <td>
              <template v-if="line.rev !== null">
                <div class="row tight">
                  <span :title="changeSaid(line.added, line.removed) || undefined">rev {{ line.rev }}</span>
                  <span class="muted small" :title="wholeMoment(line.updated)">{{ startedAt(line.updated) }}</span>
                </div>
                <code v-if="line.changed" class="clamped">{{ line.added ? '+' : '−' }} {{ visible(line.changed) }}</code>
              </template>
              <template v-else>its first save has not finished</template>
            </td>
            <td>
              <span v-if="!runs || isPersonals(line)" class="muted">–</span>
              <LastRunCell v-else :level="level" :run="runs.last[line.id]" :since="runs.since" />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <EmptyState v-else-if="!loading && !failure && (text || tag)" title="No query fits">
      <span v-if="text">No query{{ tag ? ` tagged ${visible(tag)}` : '' }} has “{{ visible(text) }}” in its name, its tags or its SQL.</span>
      <span v-else>No query is tagged {{ visible(tag) }} any more.</span>
    </EmptyState>
    <EmptyState v-else-if="!loading && !failure" :title="`No queries in ${name} yet`">
      <span>
        A saved query keeps every text it had, and runs from here, a notebook or a pipeline. Make one with New query, or
        <TypedCommand :command="`--tenant ${level} query save NAME --file FILE --engine oracle`" />.
      </span>
    </EmptyState>
    <p v-else-if="!failure" class="muted">Asking for the queries of {{ name }}…</p>
    <div v-if="more && rows.length" class="row">
      <span class="muted small" data-rest>{{ rows.length }} of {{ library?.found }} shown</span>
      <KeyButton v-if="!full" act="showMore" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More queries</KeyButton>
      <span v-else class="muted">The list stops at {{ MOST }}: a search finds the others.</span>
    </div>
    <p v-if="unlisted.length" class="small">
      Typed, and not saved, for queries that are not listed any more:
      <template v-for="(one, at) in unlisted" :key="one.of">{{ at ? ', ' : '' }}<RouterLink v-if="one.name" class="mono" :to="pageIn(level, 'artifacts', one.of)">{{ visible(one.name) }}</RouterLink><span v-else class="mono">{{ one.of }}</span> ({{ one.status ?? 'gone' }})</template>.
    </p>
    <p class="muted small">Each save keeps the text before it, so any two revisions can be compared. Reading this page records no run.</p>
    <NewQuery v-if="making" :level="level" @cancel="making = false" @done="made" />
  </section>
</template>
