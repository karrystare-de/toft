<script setup lang="ts">
// One table of a lake: whether its rows can be used, its note, its columns, its contract, its
// history and its rows. Personal's is read-only in a tenant, and has its jobs in Personal.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeysWhile from '../../components/KeysWhile.vue'
import LevelDot from '../../components/LevelDot.vue'
import { copyText } from '../../copy'
import { useFilters } from '../../filters'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { humanSize } from '../../size'
import { many, number, visible } from '../../text'
import { when, wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import MakeTask from '../inbox/MakeTask.vue'
import PinButton from '../artifacts/PinButton.vue'
import { useVisit } from '../artifacts/visit'
import { carry } from '../queries/carried'
import ColumnsTab from './ColumnsTab.vue'
import ContractTab from './ContractTab.vue'
import { useLast } from './facts'
import HistoryTab from './HistoryTab.vue'
import { endOf, useJob } from './jobs'
import NoteBox from './NoteBox.vue'
import OtherNote from './OtherNote.vue'
import RowsTab from './RowsTab.vue'
import type { SameTable, Table } from './shapes'
import { inSql, whyNoSql } from './statement'
import TableSide from './TableSide.vue'
import { labelOf as wordOf, trustOf } from './trust'
import TrustCard from './TrustCard.vue'
import { bare, readInTenant, writer } from './words'

const props = defineProps<{ level: string; name: string }>()
const levelName = computed(() => visible(labelOf(props.level)))
const theirs = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
/** Why nothing of it can be changed here. */
const fixed = computed(() =>
  (theirs.value ? `Personal’s is read-only in ${levelName.value}: open it in Personal` : notActive(props.level)))

const page = shallowRef<Table | null>(null)
useKept('table', page)
const { failure, now } = usePoll<Table | SameTable>({
  // with its mark, a table that is as it was is not read again: a long log takes long to read
  ask: (signal) => get(inLevel(props.level, 'lakes', 'table', props.name), { mark: page.value?.mark }, signal),
  got(answer) {
    if (!('same' in answer)) page.value = answer
    else if (page.value && `${answer.archived_lakes}` !== `${page.value.archived_lakes}`) page.value = { ...page.value, archived_lakes: answer.archived_lakes }
  },
  every: () => 10_000,
  own: 'failure',
})
/** What says nothing of the table: it is asked again, and what is known of it still shows. */
const PASSES = ['CONSOLE_STOPPED', 'NOT_THE_CONSOLE', 'NO_TOKEN', 'CONSOLE_STOPPING', 'UNREADABLE_ANSWER', 'LEVEL_BUSY', 'PAGE_FAILED']
const gone = computed(() => !!failure.value && !PASSES.includes(failure.value.code))
const table = computed(() => (gone.value ? null : page.value))
useTitle(() => props.name)
/** The artifact that it is, as this level says it. */
const artifactId = computed(() => page.value?.artifact_id && (theirs.value ? `personal:${bare(page.value.artifact_id)}` : page.value.artifact_id))
const visit = useVisit(props.level, () => artifactId.value)

const { last, now: askLast } = useLast(props.level, () => (judged.value?.trust === 'writing' ? 3000 : 15_000))
const judged = computed(() => table.value && trustOf(table.value, last.value, Date.now(), theirs.value))
// a write that ended made a version, or none
watch(() => judged.value?.lastWrite?.status, (is, was) => { if (was === 'running' && is) void now() })

/** What changed without a press, for who does not see it: how a job ended, and another trust word. */
const heard = ref('')
watch(() => judged.value?.trust, (is, was) => { if (is && was && was !== 'looking') heard.value = `${visible(props.name)}: ${wordOf(is)}.` })
const summary = useJob(() => props.level, () => props.name, 'summary', () => table.value?.version_id, (how) => { heard.value = endOf('summary', how) })
const check = useJob(() => props.level, () => props.name, 'check', () => table.value?.contract.checked_as, (how) => { heard.value = endOf('check', how) })
const { running: checking, cannot: cannotCheck } = check
watch(() => check.now.value?.ended, (is) => { if (is) void askLast() })
const changedNow = () => Promise.all([now(), askLast()])
/** The answer says it already, and a long log takes long to read. */
function noted(saved?: Record<string, unknown>): Promise<void> | undefined {
  if (saved && page.value) page.value = { ...page.value, note: saved.note as string | null }
  const asked = now()
  return saved ? undefined : asked
}

const TABS = ['columns', 'contract', 'history', 'rows'] as const
type Tab = (typeof TABS)[number]
const { filters, pick } = useFilters(['tab'] as const)
const tab = computed((): Tab => TABS.find((one) => one === filters.value.tab) ?? 'columns')
const tabs = computed((): [Tab, string, string][] => {
  const of = table.value
  return [
    ['columns', 'Columns', of ? number(of.columns.length + of.more_columns) : ''],
    ['contract', 'Contract', of?.contract.unreadable ? '!' : of?.contract.count ? number(of.contract.count) : 'none'],
    ['history', 'History', of ? number(of.version + 1) : ''],
    ['rows', 'Rows', ''],
  ]
})
const at = (one: Tab) => withQuery(pageIn(props.level, 'lakes', props.name), one === 'columns' ? {} : { tab: one })
// what had the focus may show no more: its tab has it then
const [box, bar] = [useTemplateRef('box'), useTemplateRef('bar')]
watch(tab, () => {
  if (box.value?.contains(document.activeElement)) void nextTick(() => bar.value?.querySelector<HTMLElement>('[aria-current]')?.focus())
})

/** Whether a check would say more than is known now. */
const canCheck = computed(() => !!table.value?.contract.count && ['unchecked', 'outside', 'stale', 'untested'].includes(judged.value?.trust ?? ''))
/** Check the contract where the job, its log and what it finds show. */
function checkNow(): void {
  void check.start()
  void pick({ tab: 'contract' })
}

const tiles = computed((): [string, string, string, string?][] => {
  const of = table.value
  if (!of) return []
  const refuses = of.contract.rules?.filter(({ level }) => level === 'error').length ?? 0
  return [
    ['Rows', of.rows === null ? '–' : number(of.rows), of.rows === null ? 'the log does not say' : `at version ${of.version}`],
    ['Last written', when(of.at), writer(of, judged.value?.lastWrite) || `as version ${of.version}`, wholeMoment(of.at)],
    ['Size', humanSize(of.bytes), many(of.files, 'file')],
    ['Contract', of.contract.unreadable ? 'can’t be read' : of.contract.count ? many(of.contract.count, 'rule') : 'none',
      of.contract.unreadable ? 'set it again' : of.contract.count ? `${number(refuses)} refuse${refuses === 1 ? 's' : ''} a write` : 'nothing is promised'],
  ]
})
async function copyName(): Promise<void> {
  const [text, what] = theirs.value ? [readInTenant(bare(props.name)), 'the call'] : [props.name, 'the name']
  if (await attempt(() => copyText(text, what))) tell(`Copied ${visible(text)}.`)
}
const router = useRouter()
const noSql = computed(() => (theirs.value ? `A statement here reads the lakes of ${levelName.value}, and none of Personal’s: open the table in Personal` : table.value && whyNoSql(table.value)))
const queryIt = () => carry(router, props.level, { sql: `select * from ${inSql(props.name)}`, from: props.name, runs: false })
const [lake, own] = [computed(() => bare(props.name).split('.')[0] ?? ''), computed(() => bare(props.name).split('.').slice(1).join('.'))]
</script>

<template>
  <section ref="box" class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'lakes')">Lakes</RouterLink><span>›</span><span class="mono">{{ visible(lake) }}</span><span>›</span><span class="mono">{{ visible(own) }}</span>
    </div>
    <div v-if="failure" class="stack">
      <ErrorBox :issue="failure" />
      <div v-if="gone" class="row">
        <RouterLink class="button" :to="pageIn(level, 'lakes')">See the lakes of {{ levelName }}</RouterLink>
        <RouterLink v-if="artifactId" class="button" :to="pageIn(level, 'artifacts', artifactId)">Its artifact page</RouterLink>
      </div>
      <OtherNote v-if="gone" :level="level" :name="name" />
    </div>
    <p class="hidden" role="status">{{ heard }}</p>
    <template v-if="table && judged">
      <div v-if="theirs" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ levelName }}.</b> You can read its rows here. Its note, its contract and its rows change only in Personal, where a job can also summarize or check them.</span>
        <RouterLink class="button" :to="pageIn('personal', 'lakes', bare(name))">Open in Personal</RouterLink>
      </div>
      <div class="row top">
        <div class="stack grow query-head">
          <div class="row">
            <LevelDot :personal="theirs || level === 'personal'" said />
            <h1 class="mono">{{ visible(name) }}</h1>
            <span class="pill is-quiet">lake table</span>
            <span class="pill" :class="`class-${table.classification}`">{{ table.classification }}</span>
          </div>
          <NoteBox :level="level" :table="table" :fixed="fixed" :then="noted" />
          <OtherNote :id="table.delta_id" :level="level" :name="name" />
        </div>
        <KeyButton act="queryIt" :aria-label="theirs ? undefined : 'Query it in SQL'" :unavailable="noSql" @press="queryIt">Query it</KeyButton>
        <KeyButton act="copyCall" @press="copyName">{{ theirs ? 'Copy the call that reads it' : 'Copy name' }}</KeyButton>
        <PinButton v-if="artifactId" :level="level" :of="{ id: artifactId, name }" :visit="visit" />
        <MakeTask v-if="artifactId" :level="level" :about="{ id: artifactId, what: 'table', name }" />
      </div>
      <TrustCard :level="level" :table="table" :judged="judged" :keyed="tab !== 'rows'">
        <KeyButton
          v-if="canCheck && tab !== 'contract'" act="check" small look="main"
          :unavailable="checking ? 'A job checks it now' : cannotCheck && visible(cannotCheck)" @press="checkNow"
        >Check now</KeyButton>
      </TrustCard>
      <div class="tiles">
        <div v-for="[title, value, under, tip] in tiles" :key="title" class="card tile"><span class="muted small">{{ title }}</span><b :title="tip">{{ value }}</b><span class="muted small">{{ under }}</span></div>
      </div>
      <div ref="bar" class="tabs">
        <RouterLink v-for="[one, label, many_] in tabs" :key="one" v-slot="{ href, navigate }" custom :to="at(one)">
          <a :href="href" :aria-current="tab === one ? 'page' : undefined" @click="navigate">{{ label }} <span v-if="many_" class="count">{{ many_ }}</span></a>
        </RouterLink>
      </div>
      <div v-if="tab !== 'rows'" class="cards">
        <div class="stack double-card">
          <ColumnsTab v-if="tab === 'columns'" :level="level" :table="table" :job="summary" />
          <ContractTab v-else-if="tab === 'contract'" :level="level" :table="table" :judged="judged" :job="check" :fixed="fixed" @changed="changedNow" />
          <HistoryTab v-else-if="tab === 'history'" :level="level" :table="table" />
        </div>
        <TableSide :level="level" :table="table" />
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the table…</p>
    <KeysWhile :here="tab === 'rows' && !!page"><RowsTab v-show="tab === 'rows' && !!page" :level="level" :name="name" :gone="gone" /></KeysWhile>
  </section>
</template>
