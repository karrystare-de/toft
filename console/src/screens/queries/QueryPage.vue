<script setup lang="ts">
// One query: its text to read and to edit, its rows, and its revisions. An edited text is kept as
// the query's draft until it is saved or discarded (`keeper.ts`); a poll, a run or a save of an
// earlier text never takes a word of it. Personal's is read-only in a tenant.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { failureOf, get, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptBox from '../../components/KeptBox.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeysWhile from '../../components/KeysWhile.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageTitle from '../../components/PageTitle.vue'
import SaidWords from '../../components/SaidWords.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import TimeOf from '../../components/TimeOf.vue'
import type { Known } from '../../editor/names'
import { bindIn, OVER_LAKES } from '../../editor/sqlwords'
import { useFilters } from '../../filters'
import { followLost } from '../../focus'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { attempt, awayFrom, changed, heard, NAMES_NOTHING, notice, tell } from '../../notices'
import { usePoll } from '../../poll'
import { number, visible } from '../../text'
import { useTitle } from '../../title'
import type { Writing } from '../../typed'
import { inPage, takenBack, type Told } from '../../undos'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import type { Artifact, ArtifactPage } from '../artifacts/shapes'
import MakeTask from '../inbox/MakeTask.vue'
import UsedIn from '../pipelines/UsedIn.vue'
import { useUses } from '../pipelines/uses'
import MadeFrom from '../use/MadeFrom.vue'
import UseHere from '../use/UseHere.vue'
import type { Sent as Bind } from './binds'
import { goOnNaming, isNaming } from './carried'
import { givenOf, LAKES, namesGiven, pickedOf } from './given'
import { type Edit, editOf, type Keeper, type Left } from './keeper'
import { useLakeNames } from './lakenames'
import { NO_SUCH, useLastColumns } from './lastcolumns'
import LeftText from './LeftText.vue'
import NamesOf from './NamesOf.vue'
import { useProfileNames } from './profilenames'
import RenameQuery from './RenameQuery.vue'
import ResultCard from './ResultCard.vue'
import RevisionsTab from './RevisionsTab.vue'
import { everyRow, useRun } from './run'
import RunCard from './RunCard.vue'
import type { QueryAnswer } from './shapes'
import { movedBy, type Sent, useToRun } from './torun'
import { useYeses } from './yeses'

const props = defineProps<{ level: string; name: string }>()
const router = useRouter()
const levelName = computed(() => visible(labelOf(props.level)))
let here = true
onBeforeUnmount(() => {
  here = false
  keeper.value?.leave()
  left.value?.keeper.leave()
})

const { filters, pick, one } = useFilters(['tab', 'rev', 'from', 'to'] as const)
const inRevisions = computed(() => filters.value.tab === 'revisions')
const [from, to] = [one('from'), one('to')]
// what had the focus may show no more: its tab has it then, as after a press of the tab
const [box, tabs] = [useTemplateRef('box'), useTemplateRef('tabs')]
watch(inRevisions, () => {
  if (box.value?.contains(document.activeElement)) void nextTick(() => tabs.value?.querySelector<HTMLElement>('[aria-current]')?.focus())
})

const page = shallowRef<QueryAnswer | null>(null)
const keeper = shallowRef<Keeper<Edit>>() // none of personal's in a tenant
const left = shallowRef<Left>()
useKept('query', page)
if (page.value) knows(page.value)
const { failure, now } = usePoll<QueryAnswer>({
  ask: (signal) => get(inLevel(props.level, 'query', props.name), { rev: filters.value.rev }, signal),
  got: knows,
  every: () => 10_000,
  key: () => filters.value.rev,
  own: 'failure',
})
/** What the server says of the query, and of what was typed for it: here, before a reload or on
 * another page. */
function knows(answer: QueryAnswer): void {
  const before = page.value?.query
  page.value = answer
  if (!answer.typed) return
  const { id, name } = answer.query
  const its = editOf(props.level, id)
  if (keeper.value !== its) {
    if (keeper.value && before) isAnother(before, keeper.value)
    its.shows(name)
    keeper.value = its
  }
  const was = its.seen(answer.typed)
  if (!was) return
  const now = its.state.text
  const { sql, rev, latest } = answer.query
  // it is no draft any more, and could be none
  if (!now && rev === latest && sql === was.sql) return tell(`${name} was saved elsewhere: this text is its rev ${rev}`, { on: awayFrom(props.level, 'a query was saved elsewhere.') })
  heard(
    now ? `${name} was typed on elsewhere, and that text shows now` : `The edit of ${name} was saved or thrown away elsewhere`,
    props.level, () => its.back(was, now),
  )
}
/** Another query has the name now. What was typed for the one of before shows beside it: it is no
 * edit of this one. */
function isAnother({ id, name, engine }: QueryAnswer['query'], its: Keeper<Edit>): void {
  saveFailure.value = null
  if (!its.state.text) {
    its.leave()
    tell(`${name} is another query now`, { hint: 'The one that was here was renamed or archived.', on: awayFrom(props.level, 'a query that was open was renamed or archived.') })
    return
  }
  left.value?.keeper.leave()
  left.value = { id, name, engine, keeper: its }
}
const gone = computed(() => (failure.value?.code === 'QUERY_NOT_FOUND' ? failure.value : null))
const query = computed(() => page.value?.query)
useTitle(() => query.value?.name)
const { uses, failure: noUses } = useUses(props.level, { query: props.name })

const personal = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
const bare = computed(() => props.name.replace(/^personal:/, ''))
/** Why nothing of it can be changed here. */
const fixed = computed(() =>
  (personal.value ? `Personal’s is read-only in ${levelName.value}: open it in Personal` : notActive(props.level)))

// -- its text ---------------------------------------------------------------------------------

const draft = computed(() => keeper.value?.state.text ?? undefined)
const moving = ref(false) // an edit of an older revision began, and the address still names that one
watch(() => filters.value.rev, () => { moving.value = false })
/** Whether the editor has the edited text, and not a revision's. */
const editing = computed(() => !!draft.value && (!filters.value.rev || moving.value))
/** Whether the text of the revision that was picked is on its way. */
const waiting = computed(() => !!filters.value.rev && !moving.value && filters.value.rev !== String(query.value?.rev))
const isLatest = computed(() => query.value?.rev === query.value?.latest)
const readOnly = computed(() =>
  !!fixed.value || waiting.value || query.value?.sql == null || (!!draft.value && !editing.value))
const text = computed({
  get: () => (editing.value ? draft.value?.sql ?? '' : query.value?.sql ?? ''),
  set: (sql) => edit(sql),
})
function edit(sql: string): void {
  const [of, was] = [query.value, draft.value]
  if (!of || of.sql === null || readOnly.value) return
  if (!was) {
    keeper.value?.typed({ sql, after: of.latest, rev: of.rev })
    if (!filters.value.rev) return
    moving.value = true
    void pick({ rev: '' }, 'replace')
    return
  }
  // typed back to what is saved: nothing is edited any more
  const same = isLatest.value && was.after === of.latest && sql === of.sql
  keeper.value?.typed({ ...was, sql }, same)
}
// what an archived tenant did not take goes once it is back
watch(fixed, (is) => { if (!is && draft.value && keeper.value?.state.phase === 'failing') keeper.value.again().catch(() => {}) })
const sqlBox = useTemplateRef<InstanceType<typeof SqlEditor>>('sqlBox')
const toText = () => { if (document.activeElement === document.body) sqlBox.value?.focus() }
const edited = computed(() => draft.value?.sql)
/** Another revision that is the latest since the edit began, a new one or an earlier one again: a
 * save would leave out what it changed. */
const meanwhile = computed(() =>
  (draft.value && query.value && query.value.latest !== draft.value.after ? query.value.latest : null))
// what is pressed for a text that waits goes with it, and the reader goes on in the text
followLost(() => [editing.value, meanwhile.value, left.value?.keeper.state.text], () => sqlBox.value)
/** What a new text becomes: the latest revision may be an earlier one again. */
const nextRev = computed(() => Math.max(query.value?.latest ?? 0, query.value?.revisions[0]?.rev ?? 0) + 1)
const showRev = (rev: string) => pick({ rev: rev === 'edited' || (!draft.value && rev === String(query.value?.latest)) ? '' : rev })

const { alone } = useOneAtATime()
const discard = () => alone(async () => {
  const [of, its] = [query.value, keeper.value]
  let was: Edit | null = null
  if (!of || !its?.state.text || !await attempt(async () => { was = await its.discard() })) return
  const [back, now] = [was as Edit | null, its.state.text]
  changed(`Discarded the edit of ${of.name}${now ? ': the one that was typed elsewhere shows now' : ''}`, back ? inPage(its.level, 'what was typed was discarded', () => its.back(back, now)) : undefined, { on: awayFrom(its.level, 'what was typed was discarded.') })
})
const saveFailure = shallowRef<Issue | null>(null)
watch(text, () => { saveFailure.value = null })
/** Keep the text that shows as the latest revision. */
function save(): void {
  if (editing.value && meanwhile.value) tell(`Rev ${meanwhile.value} is the latest now`, { hint: 'See what it changed first, or save over it.', on: NAMES_NOTHING })
  else void saveOver()
}
interface Saved extends Told { rev: number; latest: number; new: boolean; saved_at: string; binds: string[]; warnings?: Issue[] }
/** The same, over a revision that is the latest since the edit began. */
const saveOver = (over?: number) => alone(async () => {
  const [of, level, its] = [query.value, props.level, keeper.value]
  const was = editing.value ? draft.value : undefined
  const sql = was ? was.sql : of?.sql
  const before = over ?? was?.after ?? of?.latest
  if (!of || fixed.value || sql == null || waiting.value) return
  saveFailure.value = null
  const send = (writing?: Writing) => post<Saved>(inLevel(level, 'query', props.name, 'save'), { sql, engine: of.engine, after: before, of: of.id, ...writing })
  const shows = (saved: Saved) => {
    if (here && page.value) page.value = { ...page.value, query: { ...of, sql, rev: saved.rev, latest: saved.latest, saved_at: saved.saved_at, binds: saved.binds } }
  }
  try {
    const saved = was && its ? await its.saving(send, (done, since) => {
      shows(done)
      // what was typed while it was saved is an edit of the text that was
      return since && since.sql !== sql ? { ...since, after: done.latest, rev: done.rev } : null
    }) : await send()
    if (!was) shows(saved)
    if (saved.latest === before) tell(`Rev ${saved.rev} of ${of.name} has this text already`, { warnings: saved.warnings, on: awayFrom(props.level, 'nothing was saved, as the query has that text already.') })
    else {
      const [said, hint] = saved.new
        ? [`Saved ${of.name} as rev ${saved.rev}`, `Rev ${before} is kept, and what used it still has it.`]
        : [`Rev ${saved.rev} of ${of.name} ${was ? 'has this text already, and is' : 'is'} the latest now`]
      changed(said, takenBack(level, saved, () => { if (here) void now() }, async (undo) => {
        await undo()
        if (!was || !its || await its.reopen(was)) return
        return `What was typed since is still the edit of ${of.name}. The text that was saved is its rev ${saved.rev}.`
      }), { hint, warnings: saved.warnings })
    }
    if (!here) return
    if (filters.value.rev) void pick({ rev: '' })
    void now()
  } catch (error) {
    const why = failureOf(error)
    if (here) {
      if (query.value?.id === of.id) saveFailure.value = why // else what was typed shows beside another query, not saved
      void now()
    } else await attempt(() => Promise.reject(why)) // its reader is elsewhere: the edit is kept, and they hear why
  }
})

const renaming = ref(isNaming(props.level, props.name))
const renameButton = useTemplateRef('renameButton')
watch(renaming, (open) => { if (!open) void nextTick(() => renameButton.value?.focus()) })
async function renamed(name: string, answer: Told, isTypedOn: boolean): Promise<void> {
  const [was, level] = [props.name, props.level]
  const at = (which: string) => pageIn(level, 'queries', which)
  const follow = (old: string, next: string) => (router.currentRoute.value.path === at(old) ? router.replace(at(next)) : undefined)
  if (isTypedOn) goOnNaming(level, name)
  await follow(was, name) // first: the form that goes with this page has a word of its own to say
  changed(`Renamed ${was} to ${name}`, takenBack(props.level, answer, undefined, async (undo) => {
    await undo()
    await follow(name, was)
  }))
}

// -- its rows ---------------------------------------------------------------------------------

const results = useTemplateRef<InstanceType<typeof ResultCard>>('results')
/** What would run is a part of the text, all of the edited one, or a revision. */
const { hears, part, sql: toRun, sqlNow, refusal, sure, take } = useToRun(
  () => (personal.value ? null : sqlBox.value), () => text.value, () => (editing.value ? edited.value : undefined))
function toRows(): void {
  if (!results.value?.toRows()) tell('No rows to go to yet')
}
/** The binds of the text that would run, as the server reads them, are asked for when it is not the
 * saved one. */
const { shown, live, next, end, whole, failed: runFailure, problems, asks, known, askSoon, ready: isSure, alone: atOnce, send } = useRun(() => props.level, () => {
  // what the notice before it says, and its Undo, is worth more
  if (!notice.value?.undo && !notice.value?.failed) tell(`You left ${props.name}: its cursor was closed.`, { on: awayFrom(props.level, 'you left a query, so its cursor was closed.') })
}, () => {
  const [sql, of] = [sqlNow(), query.value]
  return sql === undefined || !of ? null : { at: inLevel(props.level, 'queries', 'binds'), body: { sql, engine: of.engine }, none: of.binds ?? [] }
})
/** What the level has by now of the one that was here: its id stays as its name goes. */
const became = shallowRef<Pick<Artifact, 'name' | 'status'> | null>(null)
watch(gone, async (is) => {
  became.value = null
  if (!is) return
  void end(true) // renamed or in the trash: its rows stay
  const id = query.value?.id
  if (!id) return
  try {
    const { artifact } = await get<ArtifactPage>(inLevel(props.level, 'artifacts', id))
    if (gone.value) became.value = artifact
  } catch { // it is in the trash, or can't be read: the page says what may have become of it
    became.value = null
  }
})
const itsName = computed(() => (became.value?.status === 'active' && became.value.name !== props.name ? became.value.name : null))
watch([editing, edited, part], askSoon, { immediate: true })
const binds = computed(() => (toRun.value !== undefined ? known.value?.binds : null) ?? query.value?.binds ?? [])
const tried = ref<string>()
const bindsIssue = computed(() => {
  if (toRun.value === undefined || known.value?.sql !== toRun.value) return null
  if (part.value?.picked && tried.value !== toRun.value) return null // words may be picked to be copied
  const { issue } = known.value
  return issue ? movedBy(issue, (part.value?.lines[0] ?? 1) - 1) : null
})
async function ready(): Promise<boolean> {
  if (waiting.value) return false
  const all = text.value
  tried.value = sqlNow()
  // one that was saved meanwhile runs as that revision
  return await isSure(refusal(), () => sqlNow() === undefined && text.value === all) && (sqlNow() === undefined || !known.value?.issue)
}

const overLakes = computed(() => query.value?.engine === OVER_LAKES)
/** What the runs are given, as the card of a run holds it, and what the last one ran on: a profile, or `LAKES`. */
const gives = computed(() => (page.value && query.value && !personal.value ? givenOf(props.level, query.value.id, page.value.typed?.run ?? null) : null))
const ranOn = shallowRef<string>()
interface Given { profile: string | null; size: number; binds: Bind[] }
/** What a run is of, as it was pressed. The question about production is answered later, and another
 * revision may show by then: what was asked about is what runs, what its rows are called and what
 * "Save all rows" writes. */
interface Pressed extends Sent { id: string; name: string; engine: string; rev: number; isLatest: boolean; text: string }
function press(): Pressed {
  const { id = '', name = '', engine = '', rev = 0, sql } = query.value ?? {}
  const now = take()
  return { ...now, id, name, engine, rev, isLatest: isLatest.value, text: now.sql ?? sql ?? '' }
}
const run = (given: Given, before?: Pressed, confirmed?: string[]) => atOnce(async () => {
  const now = before ?? press()
  const { sql, called, placed, id, rev } = now
  const { profile, size } = given
  const on = profile ?? `the lakes of ${levelName.value}`
  const begun = await send({
    path: ['query', props.name, 'rows'],
    body: { ...given, ...(sql === undefined ? { [now.isLatest ? 'seen' : 'rev']: rev, of: id } : { sql }), ...(confirmed ? { confirmed } : {}) },
    ran: {
      from: `${on}, ${called ?? (sql === undefined ? `rev ${rev}` : 'the edited text')}`, what: 'query', size, placed,
      all: everyRow(now.text, profile, now.engine, given.binds, now.name, on),
    },
    placed, on, again: (asked) => void run(given, now, asked),
  })
  if (begun && !begun.asks.length && !begun.problems.length) ranOn.value = profile ?? LAKES
})
// another query has the name now, and would run in the place of the one that was asked about
watch(() => query.value?.id, () => { asks.value = null })
// a run says so before the page's own look does: nothing ran, and the one that has the name shows
watch(() => shown.value?.error?.code, (code) => { if (code === 'QUERY_REPLACED') void now() })
/** What the box offers besides SQL's own words and the names in the text. */
const last = useLastColumns(() => shown.value, () => ranOn.value, () => (overLakes.value ? LAKES : gives.value?.profile ?? ''))
const profile = computed(() => (gives.value ? pickedOf(gives.value, page.value?.profiles ?? []) : undefined))
/** A yes to production here is for its names alone: each run asks. */
const yeses = useYeses(props.level, () => undefined, () => undefined)
const own = useProfileNames(props.level, () => profile.value, yeses, false, () => sqlBox.value?.offer())
const lakes = useLakeNames(props.level, () => overLakes.value && !personal.value)
const missed = computed(() => NO_SUCH.has(shown.value?.error?.code ?? '') && ranOn.value === profile.value?.name)
const names = computed<Known>(() => ({ ...(overLakes.value ? { tables: lakes.tables.value } : { tables: own.tables.value, unread: own.says.value, none: own.none.value }), binds: gives.value ? namesGiven(gives.value) : [], last: last.value }))
const offers = computed(() => {
  const its = overLakes.value && !personal.value ? lakes.says.value : own.offers.value
  return last.value.length ? `${its ?? 'SQL words, the names in the text'}, and the columns of the last result` : its
})
const act = computed(() => {
  if (!sure.value) return 'Run'
  if (part.value) return part.value.picked ? 'Run the picked text' : `Run statement ${part.value.no}`
  return editing.value ? 'Run the edit' : isLatest.value ? 'Run' : `Run rev ${query.value?.rev}`
})
const give = computed(() => binds.value.map((name) => bindIn(query.value?.engine ?? '', name)).join(', '))
async function copyEdited(): Promise<void> {
  if (await attempt(() => navigator.clipboard.writeText(draft.value?.sql ?? ''))) tell('Copied the edited text.')
}
</script>

<template>
  <section ref="box" class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'queries')">Queries</RouterLink><span>›</span><span class="mono">{{ visible(name) }}</span>
    </div>
    <EmptyState v-if="gone" :title="itsName ? `This query is called ${visible(itsName)} now` : 'This query is not here any more'">
      <span v-if="itsName">It was renamed from another page or a terminal.</span>
      <span v-else-if="became && became.status !== 'active'">It was {{ became.status }}: its artifact page says more.</span>
      <span v-else>It was renamed, archived or superseded, or it is of another level. <SaidWords :text="gone.hint ?? ''" /></span>
      <span v-if="keeper?.state.text">{{ keeper.state.phase !== 'kept' ? 'What you typed is on this page only: copy it.' : itsName ? 'What you typed is kept with it, and shows there.' : 'What you typed is kept with it, whatever its name is now: it is there again once the query is.' }}</span>
      <span class="row">
        <RouterLink v-if="itsName" class="button main" :to="pageIn(level, 'queries', itsName)">Go on with {{ visible(itsName) }}</RouterLink>
        <RouterLink class="button" :to="pageIn(level, 'queries')">See the queries of {{ levelName }}</RouterLink>
        <RouterLink v-if="query" class="button" :to="pageIn(level, 'artifacts', query.id)">Its artifact page</RouterLink>
        <KeyButton v-if="draft" act="copyText" @press="copyEdited">Copy the edited text</KeyButton>
      </span>
    </EmptyState>
    <div v-else-if="failure" class="stack">
      <ErrorBox :issue="failure" />
      <div v-if="filters.rev"><RouterLink :to="pageIn(level, 'queries', name)">Show its latest text</RouterLink></div>
    </div>
    <template v-if="query && !gone">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ levelName }}.</b> It is changed and run at the Personal level. To run it here, take a copy: that one is {{ levelName }}’s own.</span>
        <RouterLink class="button" :to="pageIn('personal', 'queries', bare)">Open in Personal</RouterLink>
        <UseHere :level="level" :of="{ ...query, type: 'query', kind: null, status: 'active' }" />
      </div>
      <div class="row">
        <div class="stack grow query-head">
          <div class="row">
            <LevelDot :personal="personal || level === 'personal'" said />
            <PageTitle class="mono">{{ visible(query.name) }}</PageTitle>
            <span class="pill is-quiet">query</span>
            <span class="pill is-quiet">{{ query.engine }}</span>
            <span class="pill is-quiet">rev {{ query.latest }}</span>
            <span v-if="draft" class="pill is-partial">edited, not saved</span>
          </div>
          <p v-if="query.description" class="muted">{{ visible(query.description) }}</p>
          <p class="small">
            <span v-for="tag in query.tags" :key="tag" class="tag">#{{ visible(tag) }}</span>
            <template v-if="page?.links.length">Used by <template v-for="(link, at) in page.links" :key="link.id">{{ at ? ', ' : '' }}<RouterLink :to="openIn(level, { ...link, type: link.end_type })">{{ visible(link.name) }}</RouterLink></template>. </template>
            <RouterLink :to="pageIn(level, 'artifacts', query.id)">Its artifact page</RouterLink> <span class="muted">has its tags and links, and archives it.</span>
          </p>
          <UsedIn :level="level" what="query" :uses="uses" :failed="!!noUses" none="No pipeline runs it." />
          <MadeFrom :id="query.id" :level="level" />
        </div>
        <KeyButton ref="renameButton" act="rename" :unavailable="fixed" @press="renaming = true">Rename…</KeyButton>
        <MakeTask :level="level" :about="{ id: query.id, what: 'query', name: query.name }" />
      </div>
      <div ref="tabs" class="tabs">
        <RouterLink v-slot="{ href, navigate }" custom :to="withQuery(pageIn(level, 'queries', name), filters.rev ? { rev: filters.rev } : {})">
          <a :href="href" :aria-current="inRevisions ? undefined : 'page'" @click="navigate">SQL and rows</a>
        </RouterLink>
        <RouterLink v-slot="{ href, navigate }" custom :to="withQuery(pageIn(level, 'queries', name), { tab: 'revisions', ...(filters.rev ? { rev: filters.rev } : {}) })">
          <a :href="href" :aria-current="inRevisions ? 'page' : undefined" @click="navigate">Revisions <span class="count">{{ number(query.count) }}</span></a>
        </RouterLink>
      </div>
      <LeftText v-if="left" :level="level" :left="left" :fixed="fixed" />
      <KeptBox v-if="keeper" :keeper="keeper" what="This query" :name="query.name" :fixed="fixed" @gone="toText">
        <template #default="{ text: other }"><SqlEditor :model-value="other.sql" label="The text that was typed elsewhere" :engine="query.engine" read-only /></template>
      </KeptBox>
      <div v-if="meanwhile && !keeper?.state.other" class="row changed-since" role="alert">
        <span class="grow"><b>Rev {{ meanwhile }} is the latest now, and your edit began from rev {{ draft?.after }}.</b> Your text has none of what changed.</span>
        <RouterLink class="button" :to="withQuery(pageIn(level, 'queries', name), { tab: 'revisions', from: draft?.after, to: meanwhile })">See what it changed</RouterLink>
        <KeyButton act="mine" :unavailable="fixed" @press="saveOver(meanwhile)">Save mine over it</KeyButton>
      </div>
      <KeysWhile :here="!inRevisions">
        <div v-show="!inRevisions" class="stack">
          <section class="card" aria-label="SQL">
            <div class="row">
              <label class="labelled">Showing
                <select aria-label="Showing" :value="editing ? 'edited' : String(query.rev)" @change="showRev(($event.target as HTMLSelectElement).value)">
                  <option v-if="draft" value="edited">the edited text</option>
                  <option v-for="{ rev } in query.revisions" :key="rev" :value="String(rev)">rev {{ rev }}{{ rev === query.latest ? ', the latest' : '' }}</option>
                </select>
              </label>
              <span class="muted small grow">
                <template v-if="waiting">Asking for rev {{ visible(filters.rev) }}…</template>
                <template v-else-if="query.sql === null">Its text can’t be read.</template>
                <template v-else-if="editing">Edited from rev {{ draft?.rev }}, not saved{{ fixed ? ', and read-only here' : '' }}. <KeptLine v-if="keeper" :state="keeper.state">A saved revision has this text.</KeptLine></template>
                <template v-else-if="fixed">Read-only here.</template>
                <template v-else-if="draft">There is an edited text too: pick it to go on with it. <KeptLine v-if="keeper" :state="keeper.state">A saved revision has this text.</KeptLine></template>
                <template v-else-if="isLatest">Saved <TimeOf :at="query.saved_at" />. Click the text to edit it.</template>
                <template v-else>Not the latest text. Edit it, or make it the latest again as it is.</template>
              </span>
              <KeyButton v-if="editing" act="discard" :unavailable="fixed" @press="discard">Discard the edit</KeyButton>
              <KeyButton v-if="editing" act="compare" @press="pick({ tab: 'revisions', to: 'edited' })">See the change</KeyButton>
              <KeyButton v-if="editing || !isLatest" :act="editing ? 'keepVersion' : 'restore'" :look="editing ? 'main' : 'plain'" :unavailable="fixed" @press="save">{{ editing ? `Save as rev ${nextRev}` : `Make rev ${query.rev} the latest` }}</KeyButton>
            </div>
            <SqlEditor ref="sqlBox" v-model="text" :label="`The SQL of ${visible(query.name)}`" :engine="query.engine" :read-only="readOnly" :runs="!personal" :known="names" :says="offers" @chooses="hears" @to-rows="toRows" @wants="own.wants">
              <template v-if="profile" #names><NamesOf :level="level" :of="profile" :names="own" :yeses="yeses" :keyless="live" :missed="missed" /></template>
            </SqlEditor>
            <p v-if="bindsIssue" class="problem"><SaidWords :text="bindsIssue.message" />. <SaidWords :text="bindsIssue.hint ?? ''" /></p>
            <ErrorBox v-if="saveFailure" :issue="saveFailure" />
          </section>
          <RunCard v-if="!personal" :key="query.id" :level="level" :query="query.id" :ran="page?.typed?.run ?? null" :engine="query.engine" :profiles="page?.profiles ?? []" :binds="binds" :does="act" :edited="editing || !!part" :ready="ready" :problems="problems" @run="run" />
          <ErrorBox v-if="runFailure" :issue="runFailure" />
          <p v-if="!shown && !personal && (overLakes || page?.profiles.length)" class="muted">No rows read yet. {{ give ? `Give ${give}, then run it` : 'Run it' }} to see the first rows.</p>
        </div>
      </KeysWhile>
      <RevisionsTab v-if="inRevisions" v-model:from="from" v-model:to="to" :level="level" :query="query" :edited="edited" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for the query…</p>
    <KeysWhile v-if="shown" :here="!!gone || !inRevisions">
      <ResultCard v-show="gone || !inRevisions" ref="results" :level="level" :name="name" :now="shown" :whole="whole" @next="next" @end="end()" />
    </KeysWhile>
    <RenameQuery v-if="renaming && query" :id="query.id" :level="level" :name="name" :live="live" :done="renamed" @cancel="renaming = false" />
    <ConfirmBox v-if="asks" over :title="asks.said" keep="Don’t run it" does="Run it on production" @keep="asks = null" @act="asks.again()">
      <span>Only what reads can run, and its load is on the database that people work with.</span>
    </ConfirmBox>
  </section>
</template>
