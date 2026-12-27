<script setup lang="ts">
// Whether the rows of a table can be used as they are, and why: what its last write or check came
// to, in words, with the error of the one that did not go well.
import { computed, shallowRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel, type Issue } from '../../api'
import { besidesReport } from '../../brokenrows'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyHint from '../../components/KeyHint.vue'
import { ACTS } from '../../acts'
import TimedWords from '../../components/TimedWords.vue'
import { ariaKeys, useKey } from '../../keys'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { timed } from '../../time'
import { madeBy } from '../runs/filters'
import type { Run } from '../runs/shapes'
import type { Table } from './shapes'
import { type Judged, lookOf, type Trust, type Went } from './trust'
import TrustPill from './TrustPill.vue'
import { many, written } from './words'

const props = defineProps<{
  level: string; table: Table; judged: Judged
  /** Whether its key opens the run: the rows have a run of their own. */
  keyed?: boolean
}>()
const trust = computed(() => props.judged.trust)
const write = computed(() => props.judged.lastWrite)
const tested = computed(() => props.judged.tested)
const rules = computed(() => many(props.table.contract.count ?? 0, 'rule'))
const wrote = computed(() => (props.table.at ? `Written ${written(props.table, write.value)}.` : 'The log does not say when it was written.'))
const asBefore = computed(() => `The table is as it was before: version ${props.table.version}. ${wrote.value}`)
const theirs = computed(() => props.table.level !== props.level)
const NOT_HERE = 'Personal’s own history isn’t read here, so what a write or a check found there isn’t known on this page.'

/** `rule 2 (unique): 3 violations, rule 4 (not_null)`: the first of them. */
function named(went: Went[]): string {
  const some = went.slice(0, 5).map(({ place, violations }) => {
    const type = props.table.contract.rules?.find((rule) => rule.place === place)?.type
    return `rule ${place}${type ? ` (${type})` : ''}${violations === null ? '' : `: ${many(violations, 'violation')}`}`
  })
  return `${some.join(', ')}${went.length > 5 ? ` and ${went.length - 5} more` : ''}`
}
const brokenBy = (runs: boolean) => named((tested.value?.broken ?? []).filter(({ violations }) => (violations !== null) === runs))
const when = computed(() => (tested.value?.by === 'check'
  ? `Checked ${timed(tested.value.at)} at version ${props.table.version}. ${wrote.value}` : `The write tested them. ${wrote.value}`))
/** What a test of these rows says no more once something else changed: other tables, or the time. */
const asOf = computed(() => {
  const { others, fresh_for_s: fresh } = props.table.contract
  const why = [
    ...(others?.length ? [`it looks into ${others.map(visible).join(', ')}, which may have changed since`] : []),
    ...(fresh == null ? [] : ['it says how old the newest rows may be']),
  ]
  return why.length ? ` That is as of ${timed(tested.value?.at)}: ${why.join(', and ')}.` : ''
})

const said = computed((): [head: string, text: string] => {
  const { table } = props
  const at = write.value ? timed(write.value.started_at) : ''
  switch (trust.value) {
    case 'writing': return ['It is being written now.', `${write.value ? `A write began ${at} ${visible(madeBy(write.value))}. ` : ''}Until it ends you read version ${table.version}. ${wrote.value}`]
    case 'refused': return [`The last write was refused, ${at}.`, `The rows as it would have left them break the contract. ${asBefore.value}`]
    case 'failed': return [`The last write failed, ${at}.`, asBefore.value]
    case 'broken': return ['Its rows break the contract.', `A check of version ${table.version} found it, ${timed(tested.value?.at)}. A check changes nothing: the rows are still there. ${wrote.value}`]
    case 'untested': return ['Not every rule of its contract was tested.', `It could not run on the table: ${brokenBy(false)}. A column that it names may be missing. ${when.value}`]
    case 'warned': return ['Its contract is kept, with warnings.', `Its rows break ${brokenBy(true)}. A warn rule lets them through. ${when.value}${asOf.value}`]
    case 'stale': return ['Its rows may be too old for its contract.', `It says how old the newest of them may be, and that time has passed since they were ${tested.value?.by === 'check' ? 'checked' : 'written'}. A check says how they are now. ${when.value}`]
    case 'outside': return ['The last version was written outside toft.', `No run made version ${table.version}, so toft can say when it was written (${timed(table.at)}) and not from what. ${table.contract.count ? `Whether its rows keep the ${rules.value} of its contract, nobody has checked.` : 'It has no contract.'}`]
    case 'unchecked': return ['Nobody has tested its rows by its contract.', `The contract is newer than they are, or an older toft wrote them. Setting a contract opens no table, so nobody knows yet whether these ${table.rows === null ? 'rows' : many(table.rows, 'row')} keep it. ${wrote.value}`]
    case 'unreadable': return ['Its contract can’t be read.', `So nobody can say what its rows keep. ${wrote.value}`]
    case 'none': return [wrote.value, `It has no contract: a write is tested against its columns and types, and nothing else.${theirs.value ? ` ${NOT_HERE}` : ''}`]
    case 'personal': return ['Whether its rows keep its contract is told in Personal.', `${NOT_HERE} ${wrote.value}`]
    case 'looking': return ['Asking how its last write went…', wrote.value]
    case 'untold': return ['How its last write went can’t be told now.', `The console did not answer, and is asked again. Until it does, nobody can say here how far the rows can be trusted. ${wrote.value}`]
    default: return tested.value?.by === 'check'
      ? ['Its contract is kept.', `${when.value}${asOf.value}`]
      : [wrote.value, `Every write through toft must keep the ${rules.value} of its contract.${asOf.value}`]
  }
})
/** The run that it is about, and the level whose history has it: a check is of the level it was
 * made in, a write of the table's own. */
const about = computed(() => {
  if (['writing', 'refused', 'failed'].includes(trust.value)) return write.value ? { run: write.value.run_id, level: props.level } : null
  if (tested.value?.by === 'check' && tested.value.run) return { run: tested.value.run, level: props.level }
  return props.table.run_id ? { run: props.table.run_id, level: props.table.level } : null
})
const router = useRouter()
const address = computed(() => about.value && pageIn(about.value.level, 'runs', about.value.run))
const has = computed(() => props.keyed && !!address.value)
useKey(() => (has.value ? 'openRun' : undefined), () => { if (address.value) void router.push(address.value) }, { does: () => 'Open the run' })
const WRONG: Trust[] = ['refused', 'failed', 'broken']
const wrong = computed(() => (WRONG.includes(trust.value) ? about.value?.run ?? '' : ''))
const errors = shallowRef<{ of: string; errors: Issue[] }>({ of: '', errors: [] })
usePoll({
  ask: async (signal) => {
    const of = wrong.value
    return { of, errors: of ? (await get<Run>(inLevel(about.value?.level ?? props.level, 'runs', of), {}, signal)).result?.errors ?? [] : [] }
  },
  got: (answer) => { errors.value = answer },
  every: () => null,
  key: () => wrong.value,
})
</script>

<template>
  <section class="card trust-card" :class="lookOf(trust)" aria-label="Trust">
    <div class="row">
      <TrustPill :trust="trust" />
      <span class="grow"><b><TimedWords :text="said[0]" /></b> <TimedWords :text="said[1]" /></span>
      <RouterLink v-if="address" class="button small" :to="address" :aria-keyshortcuts="has ? ariaKeys(ACTS.openRun) : undefined">Open the run<KeyHint v-if="has" act="openRun" /></RouterLink>
      <slot />
    </div>
    <template v-if="wrong && errors.of === wrong"><ErrorBox v-for="(issue, at) in errors.errors" :key="at" :issue="besidesReport(issue)" /></template>
  </section>
</template>
