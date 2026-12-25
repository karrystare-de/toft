<script setup lang="ts">
// A table's contract: its rules in words, how the last check of them went, and what sets, replaces
// or clears it. A change takes the place of the contract that shows here and of no other, and its
// Undo brings that one back.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { Failure, failureOf, type Issue } from '../../api'
import { useOneAtATime, useRefused } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import DataGrid from '../../components/DataGrid.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { followLost } from '../../focus'
import { changed } from '../../notices'
import { visible } from '../../text'
import { startedAt } from '../../time'
import CallBox from '../search/CallBox.vue'
import type { Started } from '../search/form'
import type { Left } from '../search/left'
import { failureIn } from '../search/started'
import { keepTyped, setContract, typedOf } from './contract'
import JobCard from './JobCard.vue'
import type { OneJob } from './jobs'
import type { Table, Verdict } from './shapes'
import { type Judged, type Went, wentOf } from './trust'
import { many, number } from './words'

const props = defineProps<{
  level: string; table: Table; judged: Judged; job: OneJob
  /** Why it can't be changed here. */
  fixed: string | null
}>()
/** The contract is another now. */
const emit = defineEmits<{ changed: [] }>()
const { now, kept, running, cannot, start } = props.job
const contract = computed(() => props.table.contract)
const rules = computed(() => contract.value.rules ?? [])
const has = computed(() => !!contract.value.count || !!contract.value.unreadable)
/** What is in the place of a contract that is changed: '' when there is none, or none that can be
 * read. */
const seen = () => ({ id: contract.value.id ?? '', text: contract.value.text ?? '' })
let left = false
onBeforeUnmount(() => { left = true })

// -- setting and clearing it -------------------------------------------------------------------

interface Setting {
  title: string; sent: Record<string, string>; filled: Record<string, string>
  /** What was typed is of a contract that is there no more. */
  since: boolean; keeps: Left
  then: (ended?: Started) => void; said: (report: Record<string, unknown>) => string; undo: (now: Started) => (() => Promise<unknown>) | null
}
const setting = shallowRef<Setting | null>(null)
const setButton = useTemplateRef('setButton')
function set(): void {
  const [level, table, was, unreadable] = [props.level, props.table.table, seen(), contract.value.unreadable]
  const [typed, kept] = [typedOf(level, table), keepTyped(level, table, was.id)]
  setting.value = {
    title: `Contract of ${table}`,
    sent: { table, replaces: was.id },
    filled: was.text ? { rules: was.text } : {},
    since: !!typed && typed.was !== was.id,
    keeps: kept,
    then: (ended) => {
      if (ended && !failureIn(ended)) kept.drop()
      if (!left) emit('changed')
    },
    said: ({ rules: count, cleared }) => (cleared ? saysCleared(table) : `Set the contract of ${visible(table)}: ${many(Number(count), 'rule')} (dataset.contract).`),
    undo: ({ report }) => {
      const replaces = report?.cleared ? '' : String(report?.id)
      if (was.text) return () => setContract(level, table, { replaces, rules: was.text })
      // one that can't be read has no text to bring back
      return unreadable || report?.cleared ? null : () => setContract(level, table, { replaces, clear: true })
    },
  }
}
const saysCleared = (table: string) => `Cleared the contract of ${visible(table)} (dataset.contract).`
const { alone, making } = useOneAtATime()
const { refused, refuse } = useRefused()
const clear = () => alone(async () => {
  const [level, table, was] = [props.level, props.table.table, seen()]
  refused.value = null
  try {
    const { warnings } = await setContract(level, table, { clear: true, replaces: was.id })
    const undo = () => setContract(level, table, { replaces: '', rules: was.text }).finally(() => emit('changed'))
    changed(saysCleared(table), was.text ? undo : undefined, undefined, warnings)
  } catch (error) {
    refuse(failureOf(error), `The contract of ${visible(table)} was not cleared`)
  }
  emit('changed')
})
/** One that can't be read is asked about first: it has no text for an Undo to bring back. */
const asking = ref(false)
const press = () => { if (contract.value.unreadable) asking.value = true; else void clear() }
function yes(): void {
  asking.value = false
  void clear()
}
followLost(has, () => setButton.value) // another of the two is there now
const typedNow = computed(() => !setting.value && !!typedOf(props.level, props.table.table))
const why = computed(() => props.fixed ?? making.value)

// -- the check of it ---------------------------------------------------------------------------

/** What the last check that this page started found, when it was of these rules at this version. */
const verdicts = computed(() => (now.value?.ended && now.value.checked_as === contract.value.checked_as ? now.value.verdicts : null))
const older = computed(() => !!now.value?.verdicts && !verdicts.value)
const verdictOf = (place: number): Verdict | undefined => verdicts.value?.find((one) => one.place === place)
/** How each rule went the last time that is known of: that check, the write that was refused, or
 * what run history and the version's commit keep of the last test of these rows: counts alone. */
const went = computed((): { by: string; broken: Went[] } | null => {
  // one that failed on no row could not run
  if (verdicts.value) return { by: 'Last check', broken: verdicts.value.filter(({ passed }) => !passed).map(({ place, violations }) => ({ place, violations: violations || null })) }
  const { trust, lastWrite, tested } = props.judged
  if (trust === 'refused' && lastWrite && lastWrite.contract_id === contract.value.id) return { by: 'The refused write', broken: wentOf(lastWrite.broken) }
  return tested ? { by: tested.by === 'check' ? 'Last check' : 'The last write', broken: tested.broken } : null
})
const howWent = (place: number) => went.value?.broken.find((one) => one.place === place)
const broke = ({ violations }: Went) => (violations === null ? 'could not run' : many(violations, 'violation'))
const samples = computed(() => (verdicts.value ?? []).filter(({ passed, sample }) => !passed && sample.rows.length))
const cannotCheck = computed(() => {
  if (running.value) return 'A job checks it now'
  if (contract.value.unreadable) return 'Its contract can’t be read'
  return cannot.value && visible(cannot.value)
})
const checkButton = useTemplateRef('checkButton')
followLost(running, () => checkButton.value)
const whole = (sample: Verdict['sample']) => async (row: number, column: number): Promise<string> => {
  const cell = sample.rows[row]?.[column]
  if (cell == null) throw new Failure({ code: 'NO_CELL', message: 'the page has no such cell' } satisfies Issue)
  return cell
}
const columnsOf = (sample: Verdict['sample']) => sample.columns.map((name) => ({ name, type: '', kind: 'text' }))
const said = computed(() => {
  if (verdicts.value) return `Checked ${startedAt(kept.value?.at)} at version ${now.value?.version}.`
  if (older.value) return `The last check, ${startedAt(kept.value?.at)}, was of another version or of other rules.`
  const { trust, tested } = props.judged
  if (trust !== 'refused' && tested?.by === 'check') return `Checked ${startedAt(tested.at)} at version ${props.table.version}. The rows that break a rule show here only right after a check.`
  return 'Every write through toft tests its rows by it. A check tests the rows that are there now, in a job.'
})
</script>

<template>
  <div class="stack">
    <template v-if="has">
      <p class="muted small">{{ said }}</p>
      <div class="row">
        <KeyButton ref="setButton" keys="Alt+R" :unavailable="why" @press="set">Set other rules…</KeyButton>
        <KeyButton keys="Alt+X" look="danger" :unavailable="why" @press="press">Clear it</KeyButton>
        <KeyButton ref="checkButton" keys="Alt+K" :unavailable="cannotCheck" @press="start">{{ now?.ended ? 'Check again' : 'Check now' }}</KeyButton>
      </div>
      <p v-if="typedNow" class="small">The rules you typed are kept: “Set other rules” has them.</p>
      <ConfirmBox v-if="asking && contract.unreadable" danger :title="`Clear the contract of ${visible(table.table)}?`" keep="Keep it" act="Yes, clear it" @keep="asking = false" @act="yes">
        <span>What is kept of its rules can’t be read, so no Undo brings them back. Every write goes through then, with no rule.</span>
      </ConfirmBox>
      <ErrorBox v-if="refused" :issue="refused" />
      <JobCard :level="level" :job="job" :does="`checks version ${table.version}`" :finds="['RULE_FAILED', 'RULE_WARNING']" />
      <p v-if="contract.unreadable" class="problem">What is kept of its rules can’t be read, so every write to the table is refused. Set the rules again, or clear them.</p>
      <div v-else class="scroll">
        <table class="rules" aria-label="Rules">
          <thead><tr><th scope="col">Rule</th><th scope="col">Type</th><th scope="col">What must hold</th><th scope="col">Level</th><th scope="col">{{ went?.by ?? 'Last check' }}</th></tr></thead>
          <tbody>
            <tr v-for="rule in rules" :key="rule.place">
              <td class="muted">{{ rule.place }}</td>
              <td><span class="mono">{{ rule.type }}</span><div v-if="rule.name" class="muted under">{{ visible(rule.name) }}</div></td>
              <td>{{ visible(rule.holds) }}</td>
              <td><span class="pill" :class="rule.level === 'error' ? 'is-failed' : 'is-partial'">{{ rule.level }}</span></td>
              <td>
                <span v-if="!went" class="muted">not checked yet</span>
                <b v-else-if="howWent(rule.place)" class="broke">{{ broke(howWent(rule.place)!) }}</b>
                <span v-else class="held">kept</span>
                <div v-if="verdictOf(rule.place)?.detail" class="muted under">{{ visible(verdictOf(rule.place)?.detail ?? '') }}</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <section v-for="one in samples" :key="one.place" class="card" :aria-label="`Rows that break rule ${one.place}`">
        <h2>Rows that break rule {{ one.place }} <span class="count">{{ one.violations !== null && one.violations > one.sample.rows.length ? `the first ${one.sample.rows.length} of ${number(one.violations)}` : number(one.sample.rows.length) }}</span></h2>
        <DataGrid :label="`Rows that break rule ${one.place}`" :columns="columnsOf(one.sample)" :rows="one.sample.rows" :whole="whole(one.sample)" />
        <p class="muted small">Shown here only: run history keeps the counts, never the rows.</p>
      </section>
      <p class="muted small">An <b>error</b> rule refuses the whole write; a <b>warn</b> rule lets it through with a warning.</p>
    </template>
    <template v-else>
      <EmptyState :title="`${visible(table.table)} has no contract`">
        <span>A contract is a list of rules, such as “order_id is never null”. Once set, a write that breaks an error rule is refused, and the table stays as it was.</span>
        <KeyButton ref="setButton" keys="Alt+R" look="main" :unavailable="why" @press="set">Set a contract…</KeyButton>
      </EmptyState>
      <p v-if="typedNow" class="small">The rules you typed are kept: “Set a contract” has them.</p>
      <ErrorBox v-if="refused" :issue="refused" />
    </template>
    <CallBox
      v-if="setting" :level="level" operation="dataset.contract" :title="setting.title" :undone="!contract.unreadable" :sent="setting.sent" :filled="setting.filled"
      :shown="['rules', 'rules_scope', 'rules_file']" stays :keeps="setting.keeps" :then="setting.then" :said="setting.said" :undo="setting.undo" @done="setting = null"
    >
      <p v-if="setting.since" class="small" role="alert"><b>The contract was changed since you typed these.</b> Run puts them in the place of what is there now; “Start over” shows that.</p>
    </CallBox>
  </div>
</template>
