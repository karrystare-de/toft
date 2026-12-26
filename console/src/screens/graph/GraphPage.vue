<script setup lang="ts">
// Screen 13: every artifact of the level, and personal's read-only beside them, with the links
// between them; or the neighbours of one of them.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import CheckRow from '../../components/CheckRow.vue'
import type { Choice } from '../../components/ChoiceRow.vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { choicesFrom } from '../../counts'
import { followLost } from '../../focus'
import { useFilters } from '../../filters'
import { askGraph } from '../../graph/ask'
import GraphPicture from '../../graph/GraphPicture.vue'
import GraphSign from '../../graph/GraphSign.vue'
import { nameOf } from '../../graph/look'
import { countOf, type GraphAnswer, type GraphNode } from '../../graph/shapes'
import { useFilterKey, useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { lookingFor } from '../../looking'
import { holds, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import TagChips from '../artifacts/TagChips.vue'
import { useTags } from '../artifacts/tags'
import { wrongIn } from '../storage/backups'
import { touched } from '../storage/scopes'
import PickedCard from './PickedCard.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')
const fixed = computed(() => notActive(props.level))
const MOST = 500 // artifacts in one picture

const NARROW = ['level', 'kinds', 'tags', 'links', 'linked'] as const
const { filters, pick, one, typing } = useFilters([...NARROW, 'near', 'depth', 'picked'] as const, ['name'] as const)
const narrowed = computed(() => NARROW.some((filter) => filters.value[filter]))
const chosenLevel = one('level')
/** A filter of several values, which the address has with commas between them. */
const several = (filter: 'kinds' | 'links') => computed({
  get: () => filters.value[filter].split(',').filter(Boolean),
  set: (values: string[]) => void pick({ [filter]: values.join(',') }),
})
const kinds = several('kinds')
const links = several('links')
const near = computed(() => filters.value.near || null)
const DEPTHS: Choice[] = ['1', '2', '3', '4', '5'].map((value) => ({ value, label: value }))
const depth = computed({ get: () => filters.value.depth || '1', set: (value) => void pick({ depth: value === '1' ? '' : value }) })
const toggleLinked = () => void pick({ linked: filters.value.linked ? '' : 'true' })
useKey(() => 'unlinked', toggleLinked, { does: () => (filters.value.linked ? 'Show those with no links' : 'Hide those with no links') })

const question = computed(() => ({
  level: filters.value.level, kinds: filters.value.kinds, tags: filters.value.tags, link_types: filters.value.links,
  linked: filters.value.linked, id: near.value, depth: near.value && depth.value, limit: MOST,
}))
/** What the server said, and what it was asked. */
const found = shallowRef<{ asked: string; answer: GraphAnswer } | null>(null)
useKept('graph', found)
const { failure } = usePoll({
  ask: async (signal) => {
    const asked = JSON.stringify(question.value)
    return { asked, answer: await askGraph(props.level, question.value, found.value?.answer ?? null, signal) }
  },
  got: (now) => { if (now.asked !== found.value?.asked || now.answer !== found.value.answer) found.value = now },
  every: (): number => (failure.value ? 5000 : 15_000),
  key: () => `${JSON.stringify(question.value)} ${touched.value}`, // after a restore too
  own: 'failure',
})
const wrong = computed(() => wrongIn(props.level, failure.value))
/** The one whose neighbours were asked for is not here any more: nor is what was said of it. */
const gone = computed(() => near.value && failure.value?.code === 'ARTIFACT_NOT_FOUND')
const answer = computed(() => (gone.value ? null : found.value?.answer ?? null))
const nodes = computed(() => answer.value?.nodes ?? [])
const counts = computed(() => answer.value?.counts ?? [])
const total = computed(() => countOf(counts.value, 'total'))
const middle = computed(() => (near.value && nodes.value[0]) || null) // the one asked for comes first
const drawnLinks = computed(() => {
  const here = new Set(nodes.value.map(({ id }) => id))
  return (answer.value?.links ?? []).filter(({ target }) => here.has(target))
})
const runs = computed(() => countOf(counts.value, 'runs'))
const many = (count: number, what: string) => `${count.toLocaleString('en')} ${what}${count === 1 ? '' : 's'}`
const says = computed(() => {
  if (!answer.value) return `The artifacts of ${name.value} and the links between them.`
  const whose = !inTenant.value || chosenLevel.value === 'personal' ? 'Personal' : chosenLevel.value === 'tenant' ? name.value : `${name.value} and Personal`
  const [shown, all] = [nodes.value.length, total.value]
  const which = shown < all ? `${shown.toLocaleString('en')} of ${many(all, 'artifact')}` : many(all, 'artifact')
  const [lines, joins] = [drawnLinks.value.length, countOf(counts.value, 'links')]
  const joined = lines < joins ? `${lines.toLocaleString('en')} of ${many(joins, 'link')}` : many(lines, 'link')
  return `${whose} · ${which} · ${joined}`
})
/** What of it is not in the picture, and the way to see it. */
const isCut = computed(() => nodes.value.length < total.value || !!answer.value?.more_links
  || (answer.value?.links.length ?? 0) - drawnLinks.value.length < runs.value)
const cut = computed(() => [
  ...(answer.value && nodes.value.length < total.value
    ? [`These are the ${many(nodes.value.length, 'artifact')} ${middle.value ? 'nearest to it' : 'that changed last'}${filters.value.linked ? ', each with one it is linked to' : ''}, of ${total.value.toLocaleString('en')}. Pick a filter to see the others.`]
    : []),
  ...(answer.value?.more_links ? [`Only the newest ${many(drawnLinks.value.length, 'link')} between them show. Pick a type of link to see the others.`] : []),
  ...(runs.value ? [`${many(runs.value, 'link')} to runs ${runs.value === 1 ? 'is' : 'are'} not drawn: pick an artifact to see its own.`] : []),
])

const valuesOf = (filter: string) => counts.value.flatMap(({ filter: of, value }) => (of === filter && value !== null ? [value] : []))
/** What a filter may be narrowed to, by name, and the ones that are ticked with nothing left. A
 * document's kind may have the name of a type: they are one. */
const choices = (of: string[], picked: readonly string[]): Choice[] =>
  [...new Set([...of.flatMap(valuesOf), ...picked])].sort((a, b) => a.localeCompare(b)).map((value) => ({
    value, label: value, count: answer.value ? of.reduce((all, filter) => all + countOf(counts.value, filter, value), 0) : undefined,
  }))
const kindChoices = computed(() => choices(['kind', 'type'], kinds.value))
const linkChoices = computed(() => choices(['link_type'], links.value))
const levels = computed(() => choicesFrom(filters.value.level, answer.value && counts.value.flatMap(({ filter, value, count }) => (filter === 'level' && value !== null ? [{ value, count }] : [])), {
  order: ['tenant', 'personal'], label: (value) => (value === 'personal' ? 'Personal' : name.value),
}))
/** Documents have a kind; the others are called by their type. */
const round = computed(() => new Set([...valuesOf('kind'), 'document']))
const tags = useTags(
  () => filters.value.tags,
  () => valuesOf('tag'),
  (now) => pick({ tags: now }),
)

const text = typing('name')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const wanted = computed(() => filters.value.name)
const matches = computed(() => {
  const words = wordsOf(wanted.value)
  return words.length ? new Set(nodes.value.filter((node) => holds(nameOf(node), words)).map(({ id }) => id)) : null
})
/** Enter in the field: the first of them is picked, also of what was typed just now. */
async function toMatches(): Promise<void> {
  await pick({ name: text.value.trim() }, filters.value.name ? 'replace' : 'push')
  await nextTick()
  if (matches.value?.size) graph.value?.toFirst()
}
function clear(): void {
  text.value = '' // and what is typed and not asked for yet
  void pick({ ...Object.fromEntries(NARROW.map((filter) => [filter, ''])), name: '' })
}

/** The one that is picked. The arrows may pass many in a second: the address has the last one. */
const picked = ref<string | null>(filters.value.picked || null)
const PAUSE = 200 // ms
let timer: number | undefined
let told: string | undefined // what the address is being told, and says back in a moment
const keepPicked = () => pick({ picked: told = picked.value ?? '' }, 'replace')
watch(picked, () => {
  clearTimeout(timer)
  timer = window.setTimeout(() => void keepPicked(), PAUSE)
})
watch(() => filters.value.picked, (now) => {
  if (now !== told) picked.value = now || null // Back, or a link; and another may be picked by now
  told = undefined
})
onBeforeUnmount(() => clearTimeout(timer))
const node = computed(() => nodes.value.find(({ id }) => id === picked.value) ?? null)

const graph = useTemplateRef('graph')
useKey(() => 'intoGraph', () => graph.value?.focus(), { does: () => 'Into the graph' })
/** After a button that goes with what it did, the focus is on the graph, once there is one: a move
 * of the router alone would leave it at the start of the page. */
const page = useTemplateRef('page')
const waits = ref(false)
async function thenGraph(): Promise<void> {
  waits.value = !graph.value
  await nextTick()
  const at = document.activeElement
  if (!at?.isConnected || at.contains(page.value)) graph.value?.focus()
}
watch(graph, (now) => { if (now && waits.value) void thenGraph() })
async function alone(): Promise<void> {
  clearTimeout(timer)
  await pick({ near: picked.value ?? '', depth: '', picked: picked.value ?? '' })
  await thenGraph()
}
async function everything(): Promise<void> {
  await pick({ near: '', depth: '' })
  await thenGraph()
}
function letGo(): void {
  picked.value = null
  void thenGraph()
}
function follow(id: string): void {
  graph.value?.go(id)
  void thenGraph()
}
/** An artifact that is deleted elsewhere takes its card and its links along: the graph has the
 * focus then, or what the page says to do when that is gone too. */
followLost(answer, () => graph.value ?? page.value?.querySelector<HTMLElement>('.empty a, .empty button') ?? textBox.value)
/** Nothing in the level is its own, whatever Personal has: what to do first is said. */
const isNew = computed(() => !!answer.value && !near.value && NARROW.every((filter) => filter === 'level' || !filters.value[filter])
  && !countOf(counts.value, 'level', inTenant.value ? 'tenant' : 'personal'))
const router = useRouter()
async function open(at: GraphNode): Promise<void> {
  clearTimeout(timer)
  await keepPicked() // Back finds it picked
  await router.push(openIn(props.level, at))
}
</script>

<template>
  <section ref="page" class="page">
    <div class="row">
      <div class="grow">
        <h1>Knowledge graph</h1>
        <div class="muted" role="status">{{ says }}</div>
      </div>
      <label class="field find">
        <ShapeIcon shape="search" />
        <input
          ref="textBox" v-model="text" type="search" aria-label="Light up by name" maxlength="200" autocomplete="one-time-code" form="nowhere"
          placeholder="Light up by name" @keydown.enter="toMatches"
        >
        <KeyHint act="filter" />
      </label>
    </div>
    <div class="with-aside">
      <aside aria-label="Filters">
        <ChoiceRow v-if="inTenant" v-model="chosenLevel" name="Level" act="level" :choices="levels" />
        <p v-else class="muted small">Personal alone: what tenants hold is not shown.</p>
        <CheckRow v-if="kindChoices.length" v-model="kinds" name="Kind" act="kind" :choices="kindChoices">
          <template #default="{ choice }"><GraphSign :kind="choice.value" :round="round.has(choice.value)" /></template>
        </CheckRow>
        <TagChips :tags="tags" />
        <CheckRow v-if="linkChoices.length" v-model="links" name="Link type" act="type" :choices="linkChoices">
          <template #default="{ choice }"><GraphSign :link="choice.value" /></template>
        </CheckRow>
        <label class="check"><input type="checkbox" :checked="!!filters.linked" @change="toggleLinked">Hide those with no links <KeyHint act="unlinked" /></label>
        <KeyButton v-if="narrowed || wanted" act="clearFilters" @press="clear">Clear filters</KeyButton>
      </aside>
      <div class="graph-side">
        <div class="stack graph-main">
          <div v-if="near && !gone" class="row">
            <span class="grow">Only what is linked to <b>{{ middle ? nameOf(middle) : 'it' }}</b></span>
            <ChoiceRow v-model="depth" name="Steps away" act="steps" :choices="DEPTHS" chips named />
            <KeyButton act="everything" @press="everything">Show everything</KeyButton>
          </div>
          <div class="graph-told" role="status">
            <span v-if="!answer && !gone && !wrong" class="muted">Asking for the graph of {{ name }}…</span>
            <EmptyState v-else-if="answer && !nodes.length && !isNew" title="Nothing matches these filters">
              <span>Clear filters shows the whole graph again.</span>
            </EmptyState>
          </div>
          <EmptyState v-if="gone" title="This artifact is not here any more">
            <span>It was deleted, or it is of another level.</span>
            <KeyButton act="everything" look="main" @press="everything">Show everything</KeyButton>
          </EmptyState>
          <ErrorBox v-else-if="wrong && !answer" :issue="wrong" />
          <EmptyState v-else-if="isNew && !nodes.length" :title="`No artifacts in ${name} yet`">
            <span v-if="fixed">{{ fixed }}.</span>
            <span v-else>
              Write a document, and type another one’s title between two brackets, [[title]]: the two are linked, and this is where it
              shows. A scope, a project, a task or a query shows here too.
            </span>
            <span v-if="!fixed" class="row">
              <RouterLink class="button main" :to="pageIn(level, 'knowledge')">Write a document</RouterLink>
              <RouterLink class="button" :to="pageIn(level, 'commands', 'storage.create')">Create a scope</RouterLink>
            </span>
          </EmptyState>
          <template v-else-if="nodes.length">
            <ErrorBox v-if="wrong" :issue="wrong" />
            <div v-if="isNew" class="personal-note">
              <span class="grow"><b>{{ name }} has no artifacts yet: these are Personal’s.</b> <template v-if="fixed">{{ fixed }}.</template><template v-else>Write a document and type another one’s title between two brackets, [[title]]: it shows here, linked.</template></span>
              <RouterLink v-if="!fixed" class="button" :to="pageIn(level, 'knowledge')">Write a document</RouterLink>
            </div>
            <div class="row">
              <div class="row tight" role="group" aria-label="Zoom">
                <KeyButton act="zoomOut" look="icon" label="Zoom out" @press="graph?.further()">−</KeyButton>
                <span class="graph-scale" aria-live="off">{{ Math.round((graph?.scale ?? 1) * 100) }}%</span>
                <KeyButton act="zoomIn" look="icon" label="Zoom in" @press="graph?.closer()">+</KeyButton>
                <KeyButton act="fit" @press="graph?.fit()">Fit</KeyButton>
              </div>
              <span class="muted small grow">
                <GraphSign kind="" round /> a document <GraphSign kind="" /> any other artifact<template v-if="inTenant"> · a double edge: Personal’s</template> · pale with a dashed edge: archived or superseded
              </span>
            </div>
            <div class="graph-told small" role="status">
              <template v-if="matches?.size">“{{ visible(wanted) }}” is in {{ many(matches.size, 'name') }} here. Enter goes to the first, and then PgDn to the next.</template>
              <template v-else-if="matches">“{{ visible(wanted) }}” is in no name here. <RouterLink :to="lookingFor(pageIn(level, 'search'), wanted)">Search the whole level</RouterLink></template>
            </div>
            <div class="graph-box">
              <GraphPicture
                ref="graph" v-model:picked="picked" :level="level" :label="`Knowledge graph of ${name}`" :nodes="nodes" :links="answer?.links ?? []" :middle="middle?.id"
                :picture="near ? `${level}/${near}/${depth}` : level" :asked="found?.asked" :matches="matches" wheel @open="open"
              />
            </div>
            <div class="graph-told stack" role="status"><p v-for="note in cut" :key="note" class="note is-cut">{{ note }}</p></div>
            <p class="muted small">
              Press an artifact to see its links, and twice to open its page. By keyboard, <KeyHint act="intoGraph" /> goes to the graph: the
              arrows follow the links, Shift and an arrow goes to the nearest one, linked or not, PgUp and PgDn go through all of them by
              name, Enter opens the page and Esc lets go.
            </p>
          </template>
        </div>
        <div v-if="answer && nodes.length" class="stack graph-picked">
          <section class="card" aria-label="Picked">
            <PickedCard
              v-if="node" :level="level" :node="node" :nodes="nodes" :links="answer.links" :alone="near === node.id" :cut="isCut"
              @pick="follow" @alone="alone" @clear="letGo"
            />
            <template v-else>
              <b>Nothing picked</b>
              <span v-if="picked" class="muted">What was picked is not in this graph now: a filter leaves it out, or it went to the trash.</span>
              <span v-else class="muted">Press an artifact to see what it links to and to open its page.</span>
            </template>
          </section>
          <section class="card" aria-label="Where links come from">
            <b>Where links come from</b>
            <span class="muted">A document that says [[title]] links to it. Others are added on an artifact’s page, or made by toft: what a task is part of, what replaced what.</span>
          </section>
        </div>
      </div>
    </div>
  </section>
</template>
