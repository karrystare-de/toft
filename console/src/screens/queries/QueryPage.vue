<script setup lang="ts">
// One query: its text to read and to edit, its rows, and its revisions. An edited text is kept
// until it is saved or discarded (`drafts.ts`); a poll, a run or a save of an earlier text never
// takes a word of it. Personal's is read-only in a tenant.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeysWhile from '../../components/KeysWhile.vue'
import LevelDot from '../../components/LevelDot.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import { useFilters } from '../../filters'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { attempt, changed, notice, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import MadeFrom from '../use/MadeFrom.vue'
import UseHere from '../use/UseHere.vue'
import { draftOf, keepDraft } from './drafts'
import RenameQuery from './RenameQuery.vue'
import ResultCard from './ResultCard.vue'
import RevisionsTab from './RevisionsTab.vue'
import { useRows } from './rows'
import RunCard from './RunCard.vue'
import { bindIn, type QueryAnswer } from './shapes'
import { movedBy, type Sent, useToRun } from './torun'

const props = defineProps<{ level: string; name: string }>()
const router = useRouter()
const levelName = computed(() => visible(labelOf(props.level)))
let here = true
onBeforeUnmount(() => { here = false })

const { filters, pick, one } = useFilters(['tab', 'rev', 'from', 'to'] as const)
const inRevisions = computed(() => filters.value.tab === 'revisions')
const [from, to] = [one('from'), one('to')]
// what had the focus may show no more: its tab has it then, as after a press of the tab
const [box, tabs] = [useTemplateRef('box'), useTemplateRef('tabs')]
watch(inRevisions, () => {
  if (box.value?.contains(document.activeElement)) void nextTick(() => tabs.value?.querySelector<HTMLElement>('[aria-current]')?.focus())
})

const page = shallowRef<QueryAnswer | null>(null)
useKept('query', page)
const { failure, now } = usePoll<QueryAnswer>({
  ask: (signal) => get(inLevel(props.level, 'query', props.name), { rev: filters.value.rev }, signal),
  got: (answer) => { page.value = answer },
  every: () => 10_000,
  key: () => filters.value.rev,
  own: 'failure',
})
const gone = computed(() => (failure.value?.code === 'QUERY_NOT_FOUND' ? failure.value : null))
const query = computed(() => page.value?.query)
useTitle(() => query.value?.name)

const personal = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
const bare = computed(() => props.name.replace(/^personal:/, ''))
/** Why nothing of it can be changed here. */
const fixed = computed(() =>
  (personal.value ? `Personal’s is read-only in ${levelName.value}: open it in Personal` : notActive(props.level)))

// -- its text ---------------------------------------------------------------------------------

const draft = computed(() => (query.value ? draftOf(props.level, query.value.id) : undefined))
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
  const of = query.value
  if (!of || of.sql === null || readOnly.value) return
  const was = draft.value
  if (!was) {
    keepDraft(props.level, of.id, { sql, after: of.latest, from: of.rev })
    if (!filters.value.rev) return
    moving.value = true
    void pick({ rev: '' }, 'replace')
    return
  }
  // typed back to what is saved: nothing is edited any more
  const same = isLatest.value && was.after === of.latest && sql === of.sql
  keepDraft(props.level, of.id, same ? null : { ...was, sql })
}
const edited = computed(() => draft.value?.sql)
/** Another revision that is the latest since the edit began, a new one or an earlier one again: a
 * save would leave out what it changed. */
const meanwhile = computed(() =>
  (draft.value && query.value && query.value.latest !== draft.value.after ? query.value.latest : null))
/** What a new text becomes: the latest revision may be an earlier one again. */
const nextRev = computed(() => Math.max(query.value?.latest ?? 0, query.value?.revisions[0]?.rev ?? 0) + 1)
const showRev = (rev: string) => pick({ rev: rev === 'edited' || (!draft.value && rev === String(query.value?.latest)) ? '' : rev })

function discard(): void {
  const [of, was, level] = [query.value, draft.value, props.level]
  if (!of || !was) return
  keepDraft(level, of.id, null)
  changed(`Discarded the edit of ${of.name}`, async () => {
    if (draftOf(level, of.id)) {
      throw new Failure({ code: 'EDITED_SINCE', message: `${of.name} was edited again since`, hint: 'Discard that edit first, or go on with it.' })
    }
    keepDraft(level, of.id, was)
  })
}

const { alone } = useOneAtATime()
const saveFailure = shallowRef<Issue | null>(null)
watch(text, () => { saveFailure.value = null })
/** Keep the text that shows as the latest revision. */
function save(): void {
  if (editing.value && meanwhile.value) tell(`Rev ${meanwhile.value} is the latest now`, { hint: 'See what it changed first, or save over it.' })
  else void saveOver()
}
/** The same, over a revision that is the latest since the edit began. */
const saveOver = (over?: number) => alone(async () => {
  const [of, level] = [query.value, props.level]
  const was = editing.value ? draft.value : undefined
  const sql = was ? edited.value : of?.sql
  const before = over ?? was?.after ?? of?.latest
  if (!of || fixed.value || sql == null || waiting.value) return
  saveFailure.value = null
  try {
    const saved = await post<{ rev: number; latest: number; new: boolean; saved_at: string; binds: string[]; warnings?: Issue[] }>(
      inLevel(level, 'query', props.name, 'save'), { sql, engine: of.engine, after: before },
    )
    // what was typed while it was saved is an edit of the text that was
    const typed = was && draftOf(level, of.id)
    if (typed) keepDraft(level, of.id, typed.sql === was.sql ? null : { ...typed, after: saved.latest, from: saved.rev })
    if (!saved.new && saved.latest !== before) {
      changed(`Rev ${saved.rev} of ${of.name} ${was ? 'has this text already, and is' : 'is'} the latest now`, async () => {
        const { query: last } = await get<QueryAnswer>(inLevel(level, 'query', of.name), { rev: before })
        await post(inLevel(level, 'query', of.name, 'save'), { sql: last.sql, engine: of.engine, after: saved.latest })
        if (here) void now()
      }, undefined, saved.warnings)
    } else {
      tell(saved.new ? `Saved ${of.name} as rev ${saved.rev}` : `Rev ${saved.rev} of ${of.name} has this text already`, {
        hint: saved.new ? `Rev ${before} is kept, and what used it still has it.` : null, warnings: saved.warnings,
      })
    }
    if (!here) return
    if (page.value) page.value = { ...page.value, query: { ...of, sql, rev: saved.rev, latest: saved.latest, saved_at: saved.saved_at, binds: saved.binds } }
    if (filters.value.rev) void pick({ rev: '' })
    void now()
  } catch (error) {
    const why = failureOf(error)
    if (here) {
      saveFailure.value = why
      void now()
    } else await attempt(() => Promise.reject(why)) // its reader is elsewhere: the edit is kept, and they hear why
  }
})

const renaming = ref(false)
const renameButton = useTemplateRef('renameButton')
watch(renaming, (open) => { if (!open) void nextTick(() => renameButton.value?.focus()) })
function renamed(name: string): void {
  const [was, level] = [props.name, props.level]
  const at = (which: string) => pageIn(level, 'queries', which)
  const follow = (old: string, next: string) => (router.currentRoute.value.path === at(old) ? router.replace(at(next)) : undefined)
  renaming.value = false
  changed(`Renamed ${was} to ${name}`, async () => {
    await post(inLevel(level, 'query', name, 'rename'), { to: was })
    await follow(name, was)
  })
  void follow(was, name)
}

// -- its rows ---------------------------------------------------------------------------------

const sqlBox = useTemplateRef<InstanceType<typeof SqlEditor>>('sqlBox')
const results = useTemplateRef<InstanceType<typeof ResultCard>>('results')
/** What would run is a part of the text, all of the edited one, or a revision. */
const { chosen, part, sql: toRun, sqlNow, refusal, take } = useToRun(
  () => (personal.value ? null : sqlBox.value), () => text.value, () => (editing.value ? edited.value : undefined))
function toRows(): void {
  if (!results.value?.toRows()) tell('No rows to go to yet')
}
const { shown, live, start, next, end, whole } = useRows(() => props.level, () => {
  // what the notice before it says, and its Undo, is worth more
  if (!notice.value?.undo && !notice.value?.failed) tell(`You left ${props.name}: its cursor was closed.`)
})
watch(gone, (is) => { if (is) void end(true) }) // renamed or in the trash: its rows stay
/** Why it failed, as the text here has it. */
const why = shallowRef<Issue | null>(null)
watch(() => shown.value?.error, (error) => { why.value = error ? (shown.value?.ran.placed?.(error) ?? error) : null })
const rows = computed(() => shown.value && { ...shown.value, error: why.value })
/** The binds of the text that would run, as the server reads them, when it is not the saved one. */
const asked = shallowRef<{ sql: string; binds: string[]; issue: Issue | null } | null>(null)
let pause: number | undefined
onBeforeUnmount(() => clearTimeout(pause))
async function askBinds(): Promise<void> {
  clearTimeout(pause)
  const sql = sqlNow()
  if (sql === undefined || !query.value || asked.value?.sql === sql) return
  let answer
  try {
    const { binds } = await post<{ binds: string[] }>(inLevel(props.level, 'queries', 'binds'), { sql, engine: query.value.engine })
    answer = { sql, binds, issue: null }
  } catch (error) {
    answer = { sql, binds: asked.value?.binds ?? query.value.binds ?? [], issue: failureOf(error) }
  }
  if (sqlNow() === sql) asked.value = answer
}
watch([editing, edited, part], () => {
  clearTimeout(pause)
  pause = window.setTimeout(() => void askBinds(), 300)
}, { immediate: true })
const binds = computed(() => (toRun.value !== undefined ? asked.value?.binds : null) ?? query.value?.binds ?? [])
const tried = ref<string>()
const bindsIssue = computed(() => {
  if (toRun.value === undefined || asked.value?.sql !== toRun.value) return null
  if (part.value?.picked && tried.value !== toRun.value) return null // words may be picked to be copied
  const { issue } = asked.value
  return issue ? movedBy(issue, (part.value?.lines[0] ?? 1) - 1) : null
})
async function ready(): Promise<boolean> {
  if (waiting.value) return false
  if ((runFailure.value = refusal())) return false
  tried.value = sqlNow()
  if (tried.value === undefined) return true
  if (asked.value?.issue) asked.value = { ...asked.value, sql: '' } // it may have been the console
  await askBinds()
  await nextTick() // the form has a field for each
  return here && asked.value?.sql === sqlNow() && !asked.value?.issue
}

interface Given { profile: string; size: number; binds: object[] }
const problems = shallowRef<{ field: string; message: string; hint: string }[]>([])
const runFailure = shallowRef<Issue | null>(null)
const asks = shallowRef<{ said: string[]; again: () => void } | null>(null)
const starting = ref(false)
async function run(given: Given, sent?: Sent, rev = query.value?.rev ?? 0, confirmed?: string[]): Promise<void> {
  if (starting.value) return
  starting.value = true
  problems.value = []
  runFailure.value = asks.value = null
  const now = sent ?? take()
  const { sql, called, placed } = now
  try {
    const begun = await start(
      ['query', props.name, 'rows'],
      { ...given, ...(sql === undefined ? { rev } : { sql }), once: crypto.randomUUID(), ...(confirmed ? { confirmed } : {}) },
      { from: `${given.profile}, ${called ?? (sql === undefined ? `rev ${rev}` : 'the edited text')}`, what: 'query', size: given.size, placed },
    )
    problems.value = begun.problems
    // what is asked about is what runs, whatever is typed meanwhile
    if (begun.asks.length) asks.value = { said: begun.asks, again: () => void run(given, now, rev, begun.asks) }
  } catch (error) {
    runFailure.value = placed(failureOf(error))
  } finally {
    starting.value = false
  }
}
const act = computed(() => {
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
    <EmptyState v-if="gone" title="This query is not here any more">
      <span>It was renamed, archived or superseded, or it is of another level. {{ visible(gone.hint ?? '') }}</span>
      <span class="row">
        <RouterLink class="button" :to="pageIn(level, 'queries')">See the queries of {{ levelName }}</RouterLink>
        <RouterLink v-if="query" class="button" :to="pageIn(level, 'artifacts', query.id)">Its artifact page</RouterLink>
        <KeyButton v-if="draft" keys="Alt+C" @press="copyEdited">Copy the edited text</KeyButton>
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
        <UseHere :level="level" :of="{ ...query, type: 'query' }" />
      </div>
      <div class="row">
        <div class="stack grow query-head">
          <div class="row">
            <LevelDot :personal="personal || level === 'personal'" :read-only="personal" />
            <h1 class="mono">{{ visible(query.name) }}</h1>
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
          <MadeFrom :id="query.id" :level="level" />
        </div>
        <KeyButton ref="renameButton" keys="Alt+E" :unavailable="fixed" @press="renaming = true">Rename…</KeyButton>
      </div>
      <div ref="tabs" class="tabs">
        <RouterLink v-slot="{ href, navigate }" custom :to="withQuery(pageIn(level, 'queries', name), filters.rev ? { rev: filters.rev } : {})">
          <a :href="href" :aria-current="inRevisions ? undefined : 'page'" @click="navigate">SQL and rows</a>
        </RouterLink>
        <RouterLink v-slot="{ href, navigate }" custom :to="withQuery(pageIn(level, 'queries', name), { tab: 'revisions', ...(filters.rev ? { rev: filters.rev } : {}) })">
          <a :href="href" :aria-current="inRevisions ? 'page' : undefined" @click="navigate">Revisions <span class="count">{{ query.count }}</span></a>
        </RouterLink>
      </div>
      <div v-if="meanwhile" class="row changed-since" role="alert">
        <span class="grow"><b>Rev {{ meanwhile }} is the latest now, and your edit began from rev {{ draft?.after }}.</b> Your text has none of what changed.</span>
        <RouterLink class="button" :to="withQuery(pageIn(level, 'queries', name), { tab: 'revisions', from: draft?.after, to: meanwhile })">See what it changed</RouterLink>
        <KeyButton keys="Alt+Y" :unavailable="fixed" @press="saveOver(meanwhile)">Save mine over it</KeyButton>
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
                <template v-else-if="editing">Edited from rev {{ draft?.from }}, not saved{{ fixed ? ', and read-only here' : '' }}. It is kept in this page only: a reload would lose it.</template>
                <template v-else-if="fixed">Read-only here.</template>
                <template v-else-if="draft">The edited text is kept: pick it to go on with it.</template>
                <template v-else-if="isLatest">Saved <span :title="wholeMoment(query.saved_at)">{{ startedAt(query.saved_at) }}</span>. Click the text to edit it.</template>
                <template v-else>Not the latest text. Edit it, or make it the latest again as it is.</template>
              </span>
              <KeyButton v-if="editing" keys="Alt+X" @press="discard">Discard the edit</KeyButton>
              <KeyButton v-if="editing" keys="Alt+S" @press="pick({ tab: 'revisions', to: 'edited' })">See the change</KeyButton>
              <KeyButton v-if="editing || !isLatest" keys="Ctrl+S" :look="editing ? 'main' : 'plain'" :unavailable="fixed" @press="save">{{ editing ? `Save as rev ${nextRev}` : `Make rev ${query.rev} the latest` }}</KeyButton>
            </div>
            <SqlEditor ref="sqlBox" v-model="text" :label="`The SQL of ${visible(query.name)}`" :engine="query.engine" :read-only="readOnly" :runs="!personal" @chooses="chosen = $event" @to-rows="toRows" />
            <p v-if="bindsIssue" class="problem">{{ visible(bindsIssue.message) }}. {{ visible(bindsIssue.hint ?? '') }}</p>
            <ErrorBox v-if="saveFailure" :issue="saveFailure" />
          </section>
          <RunCard v-if="!personal" :level="level" :engine="query.engine" :profiles="page?.profiles ?? []" :binds="binds" :act="act" :edited="editing || !!part" :ready="ready" :problems="problems" @run="run" />
          <ErrorBox v-if="runFailure" :issue="runFailure" />
          <p v-if="!shown && !personal && page?.profiles.length" class="muted">No rows read yet. {{ give ? `Give ${give}, then run it` : 'Run it' }} to see the first rows.</p>
        </div>
      </KeysWhile>
      <RevisionsTab v-if="inRevisions" v-model:from="from" v-model:to="to" :level="level" :query="query" :edited="edited" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for the query…</p>
    <KeysWhile v-if="rows" :here="!!gone || !inRevisions">
      <ResultCard v-show="gone || !inRevisions" ref="results" :level="level" :name="name" :now="rows" :whole="whole" @next="next" @end="end()" />
    </KeysWhile>
    <RenameQuery v-if="renaming" :level="level" :name="name" :live="live" @cancel="renaming = false" @done="renamed" />
    <ConfirmBox v-if="asks" over :title="asks.said.join(' ')" keep="Don’t run it" act="Run it on production" @keep="asks = null" @act="asks.again()">
      <span>Only what reads can run, and its load is on the database that people work with.</span>
    </ConfirmBox>
  </section>
</template>
