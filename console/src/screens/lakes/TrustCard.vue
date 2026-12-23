<script setup lang="ts">
// Whether the rows of a table can be used as they are, and why: what its last write or check came
// to, in words, with the error of the one that did not go well.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt } from '../../time'
import { madeBy } from '../runs/filters'
import type { Run } from '../runs/shapes'
import type { Last, Table } from './shapes'
import { lookOf, type Trust } from './trust'
import TrustPill from './TrustPill.vue'
import { many, written } from './words'

const props = defineProps<{ level: string; table: Table; trust: Trust; last: Last | null }>()
const write = computed(() => props.last?.writes[props.table.table])
const check = computed(() => props.last?.checks[props.table.contract.checked_as ?? ''])
const rules = computed(() => many(props.table.contract.count ?? 0, 'rule'))
const wrote = computed(() => (props.table.at ? `Written ${written(props.table, write.value)}.` : 'The log does not say when it was written.'))
const asBefore = computed(() => `The table is as it was before: version ${props.table.version}. ${wrote.value}`)

const said = computed((): [head: string, text: string] => {
  const { table } = props
  const at = write.value ? startedAt(write.value.started_at) : ''
  switch (props.trust) {
    case 'writing': return ['It is being written now.', `${write.value ? `A write began ${at} ${visible(madeBy(write.value))}. ` : ''}Until it ends you read version ${table.version}. ${wrote.value}`]
    case 'refused': return [`The last write was refused, ${at}.`, `Its rows broke the contract. ${asBefore.value}`]
    case 'failed': return [`The last write failed, ${at}.`, asBefore.value]
    case 'broken': return ['Its rows break the contract.', `A check of version ${table.version} found it, ${startedAt(check.value?.started_at)}. A check changes nothing: the rows are still there. ${wrote.value}`]
    case 'outside': return ['The last version was written outside toft.', `No run made version ${table.version}, so toft can say when it was written (${startedAt(table.at)}) and not from what. ${table.contract.count ? `Whether its rows keep the ${rules.value} of its contract, nobody has checked.` : 'It has no contract.'}`]
    case 'unchecked': return ['Its contract is newer than its rows.', `Setting a contract opens no table, so nobody knows yet whether these ${table.rows === null ? 'rows' : many(table.rows, 'row')} keep it. ${wrote.value}`]
    case 'unreadable': return ['Its contract can’t be read.', `So nobody can say what its rows keep. ${wrote.value}`]
    case 'none': return [wrote.value, 'It has no contract: a write is tested against its columns and types, and nothing else.']
    default: return check.value?.status === 'success'
      ? ['Its contract is kept.', `Checked ${startedAt(check.value.started_at)} at version ${table.version}. ${wrote.value}`]
      : [wrote.value, `Every write through toft must keep the ${rules.value} of its contract.`]
  }
})
/** The run that it is about, and the level whose history has it: a check is of the level it was
 * made in, a write of the table's own. */
const about = computed(() => {
  if (props.trust === 'broken' && check.value) return { run: check.value.run_id, level: props.level }
  const run = ['writing', 'refused', 'failed'].includes(props.trust) ? write.value?.run_id : props.table.run_id
  return run ? { run, level: props.table.level } : null
})
const wrong = computed(() => (['refused', 'failed', 'broken'].includes(props.trust) ? about.value?.run ?? '' : ''))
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
      <span class="grow"><b>{{ said[0] }}</b> {{ said[1] }}</span>
      <RouterLink v-if="about" class="button small" :to="pageIn(about.level, 'runs', about.run)">Open the run</RouterLink>
      <slot />
    </div>
    <template v-if="wrong && errors.of === wrong"><ErrorBox v-for="(issue, at) in errors.errors" :key="at" :issue="issue" /></template>
  </section>
</template>
