<script setup lang="ts">
// A table's contract: its rules in words, how the last check of them went, and what sets, replaces
// or clears it. A change takes the place of the contract that shows here and of no other, and its
// Undo brings that one back.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel } from '../../api'
import { areBelow } from '../../brokenrows'
import { useOneAtATime, useRefused } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimedWords from '../../components/TimedWords.vue'
import { followLost } from '../../focus'
import { changed } from '../../notices'
import { many, visible } from '../../text'
import { timed } from '../../time'
import { takenBack } from '../../undos'
import { carry } from '../queries/carried'
import CallBox from '../search/CallBox.vue'
import type { Started } from '../search/form'
import type { Left } from '../search/left'
import { failureIn } from '../search/started'
import BrokenRows from './BrokenRows.vue'
import { clearContract, keepTyped, typedOf } from './contract'
import JobCard from './JobCard.vue'
import type { OneJob } from './jobs'
import type { Rule, RuleQuery, Table, Verdict } from './shapes'
import { archivedOf, finds, hasRows } from './statement'
import { type Judged, type Went, wentOf } from './trust'
import { bare } from './words'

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
  then: (ended?: Started) => void; said: (report: Record<string, unknown>) => string
}
const setting = shallowRef<Setting | null>(null)
const setButton = useTemplateRef('setButton')
function set(): void {
  const [level, table, was] = [props.level, props.table.table, seen()]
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
  }
}
const saysCleared = (table: string) => `Cleared the contract of ${visible(table)} (dataset.contract).`
const { alone, making } = useOneAtATime()
const { refused, refuse } = useRefused(() => props.level)
const clear = () => alone(async () => {
  const [level, table, was] = [props.level, props.table.table, seen()]
  refused.value = null
  try {
    const cleared = await clearContract(level, table, was.id)
    changed(saysCleared(table), takenBack(props.level, cleared, () => emit('changed')), { warnings: cleared.warnings })
  } catch (error) {
    refuse(failureOf(error), `The contract of ${visible(table)}`, 'cleared')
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
/** How each rule went the last time that is known of, over the rows that are in the table: that check, or
 * what run history and the version's commit keep of the last test of them: counts alone. */
const went = computed((): { by: string; broken: Went[] } | null => {
  // one that failed on no row could not run
  if (verdicts.value) return { by: 'Last check', broken: verdicts.value.filter(({ passed }) => !passed).map(({ place, violations }) => ({ place, violations: violations || null })) }
  const { tested } = props.judged
  if (!tested) return null
  // beside a write that was refused, it is not the last one
  const write = notWritten.value ? `The write of version ${props.table.version}` : 'The last write'
  return { by: tested.by === 'check' ? 'Last check' : write, broken: tested.broken }
})
/** How it went over the table as a refused write would have left it: its own rows, and those that are there
 * but where it was to replace them. */
const notWritten = computed(() => {
  const { trust, lastWrite } = props.judged
  return trust === 'refused' && lastWrite && lastWrite.contract_id === contract.value.id ? { broken: wentOf(lastWrite.broken), alone: lastWrite.mode === 'overwrite' } : null
})
const tests = computed(() => [...(notWritten.value ? [{ by: 'The refused write', broken: notWritten.value.broken }] : []), went.value ?? { by: 'Last check', broken: null }])
const howWent = (place: number, broken: Went[] | null | undefined = went.value?.broken) => broken?.find((one) => one.place === place)
const broke = ({ violations }: Went) => (violations === null ? 'could not run' : many(violations, 'violation'))
/** Whether a statement can find the rows that break the rule: they are in the table, and it is one of the
 * level's own, as a statement on the Scratch page reads no other. */
const isThere = (rule: Rule) => !!howWent(rule.place)?.violations && hasRows(rule) && props.table.table === bare(props.table.table)
/** The archived lake that such a statement would have to read. */
const putAway = (rule: Rule) => archivedOf([props.table.table, rule.to], props.table)
const canFind = (rule: Rule) => isThere(rule) && !putAway(rule)
/** Where the rows are that the refused write is told of: in the table, or nowhere. */
const where = computed((): string | null => {
  if (!notWritten.value) return null
  const nowhere = 'kept nowhere: what wrote them has them.'
  if (notWritten.value.alone) return 'The refused write was to replace the table, so it was tested by its own rows alone. They are in no table, as nothing of it was kept: what wrote them has them.'
  const { version } = props.table
  const its = `The refused write was tested with the rows of version ${version}, as it would have left the table.`
  if (!went.value) return `${its} Which of the rows that broke a rule are in the table, nobody has checked: “Check now” says it. The others were ${nowhere}`
  if (!went.value.broken.length) return `${its} Version ${version} itself keeps every rule, so the rows that broke one are those that it brought. They were ${nowhere}`
  return `${its} Those of version ${version} that break a rule are counted beside it${rules.value.some(canFind) ? ', and “Query them” finds them' : ''}. The others were ${nowhere}`
})
const router = useRouter()
const { alone: aloneHere, making: writing } = useOneAtATime()
/** Take that statement to the Scratch page. It names the version that was tested, so it finds those rows
 * whatever is written meanwhile. */
const query = (rule: Rule) => aloneHere(async () => {
  const [level, { table, version, contract: { checked_as } }] = [props.level, props.table]
  refused.value = null
  try {
    const said = await get<RuleQuery>(inLevel(level, 'lakes', 'table', table, 'rule'), { place: rule.place, version, checked_as })
    if (!left) await carry(router, level, { sql: finds(table, rule, said), from: table, runs: false })
  } catch (error) {
    refuse(failureOf(error), `The statement for rule ${rule.place}`, 'written')
    emit('changed') // the table, its lake or its contract is another than what shows here
  }
})
const samples = computed(() => (verdicts.value ?? []).filter(({ passed, sample }) => !passed && sample.rows.length))
const cannotCheck = computed(() => {
  if (running.value) return 'A job checks it now'
  if (contract.value.unreadable) return 'Its contract can’t be read'
  return cannot.value && visible(cannot.value)
})
const checkButton = useTemplateRef('checkButton')
followLost(running, () => checkButton.value)
const brokenRows = useTemplateRef('brokenRows')
const said = computed(() => {
  if (verdicts.value) return `Checked ${timed(kept.value?.at)} at version ${now.value?.version}.`
  if (older.value) return `The last check, ${timed(kept.value?.at)}, was of another version or of other rules.`
  const { tested } = props.judged
  if (tested?.by === 'check') return `Checked ${timed(tested.at)} at version ${props.table.version}. The rows that break a rule show here only right after a check.`
  return 'Every write through toft tests its rows by it. A check tests the rows that are there now, in a job.'
})
</script>

<template>
  <div class="stack">
    <template v-if="has">
      <p class="muted small">
        <TimedWords :text="said" />{{ ' ' }}
        <KeyButton v-if="samples.length" alike look="link" @press="brokenRows?.go()">{{ areBelow(samples) }}</KeyButton>
      </p>
      <div class="row" data-del>
        <KeyButton ref="setButton" act="setContract" :unavailable="why" @press="set">Set other rules…</KeyButton>
        <KeyButton act="remove" look="danger" :unavailable="why" @press="press">Clear it</KeyButton>
        <KeyButton ref="checkButton" act="check" :unavailable="cannotCheck" @press="start">{{ now?.ended ? 'Check again' : 'Check now' }}</KeyButton>
      </div>
      <p v-if="typedNow" class="small">The rules you typed are kept: “Set other rules” has them.</p>
      <ConfirmBox v-if="asking && contract.unreadable" danger :title="`Clear the contract of ${visible(table.table)}?`" keep="Keep it" does="Yes, clear it" @keep="asking = false" @act="yes">
        <span>What is kept of its rules can’t be read, so no Undo brings them back. Every write goes through then, with no rule.</span>
      </ConfirmBox>
      <ErrorBox v-if="refused" :issue="refused" />
      <JobCard :level="level" :job="job" :does="`checks version ${table.version}`" :finds="['RULE_FAILED', 'RULE_WARNING']" />
      <p v-if="contract.unreadable" class="problem">What is kept of its rules can’t be read, so every write to the table is refused. Set the rules again, or clear them.</p>
      <div v-else class="scroll">
        <table class="rules" aria-label="Rules">
          <thead><tr><th scope="col">Rule</th><th scope="col">Type</th><th scope="col">What must hold</th><th scope="col">Level</th><th v-for="{ by } in tests" :key="by" scope="col">{{ by }}</th></tr></thead>
          <tbody>
            <tr v-for="rule in rules" :key="rule.place">
              <td class="muted">{{ rule.place }}</td>
              <td><span class="mono">{{ rule.type }}</span><div v-if="rule.name" class="muted under">{{ visible(rule.name) }}</div></td>
              <td>{{ visible(rule.holds) }}</td>
              <td><span class="pill" :class="rule.level === 'error' ? 'is-failed' : 'is-partial'">{{ rule.level }}</span></td>
              <td v-for="({ by, broken }, at) in tests" :key="by">
                <span v-if="!broken" class="muted">not checked yet</span>
                <b v-else-if="howWent(rule.place, broken)" class="broke">{{ broke(howWent(rule.place, broken)!) }}</b>
                <span v-else class="held">kept</span>
                <template v-if="at === tests.length - 1">
                  <div v-if="verdictOf(rule.place)?.detail" class="muted under">{{ visible(verdictOf(rule.place)?.detail ?? '') }}</div>
                  <KeyButton v-if="canFind(rule)" alike small :unavailable="writing" @press="query(rule)">Query them</KeyButton>
                  <div v-else-if="isThere(rule)" class="muted under">The lake {{ visible(putAway(rule) ?? '') }} is archived, so no statement finds them</div>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="where" class="muted small">{{ where }}</p>
      <BrokenRows ref="brokenRows" :level="level" :rules="samples" cards>
        <p class="muted small">Shown here only: run history keeps the counts, never the rows.</p>
      </BrokenRows>
      <p class="muted small">An <b>error</b> rule refuses the whole write; a <b>warn</b> rule lets it through with a warning.</p>
    </template>
    <template v-else>
      <EmptyState :title="`${visible(table.table)} has no contract`">
        <span>A contract is a list of rules, such as “order_id is never null”. Once set, a write that breaks an error rule is refused, and the table stays as it was.</span>
        <KeyButton ref="setButton" act="setContract" look="main" :unavailable="why" @press="set">Set a contract…</KeyButton>
      </EmptyState>
      <p v-if="typedNow" class="small">The rules you typed are kept: “Set a contract” has them.</p>
      <ErrorBox v-if="refused" :issue="refused" />
    </template>
    <CallBox
      v-if="setting" :level="level" operation="dataset.contract" :title="setting.title" :undone="!contract.unreadable" :sent="setting.sent" :filled="setting.filled"
      :shown="['rules', 'rules_scope', 'rules_file']" stays :keeps="setting.keeps" :then="setting.then" :said="setting.said" @done="setting = null"
    >
      <p v-if="setting.since" class="small" role="alert"><b>The contract was changed since you typed these.</b> Run puts them in the place of what is there now; “Start over” shows that.</p>
    </CallBox>
  </div>
</template>
