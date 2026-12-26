<script setup lang="ts">
// One step: what it takes and does, and what the run that is shown made of it, with the rows that
// only a run of this page can show.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, failureOf, get, inLevel, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { openNamed } from '../artifacts/address'
import { many, number } from '../lakes/words'
import SampleRows from './SampleRows.vue'
import type { Answer, Run, Step } from './shapes'
import { seconds, type Shown, type State, versionOf } from './words'

const props = defineProps<{
  level: string
  /** The pipeline, at the revision whose step this is. */
  name: string
  rev: number
  step: Step
  shown: Shown
  run: Run | null
  /** What the run told this page alone: it started it, and has its rows. */
  told: Answer | null
  /** Why the run failed, when it did in this step. */
  issue: Issue | null
}>()
const emit = defineEmits<{ pick: [id: string]; all: [] }>()

const went = computed(() => props.run?.steps?.find(({ id }) => id === props.step.id))
const STATES: Record<State, [label: string, look: string]> = {
  waiting: ['', ''], running: ['running', 'is-running'], done: ['ended well', 'is-success'], cut: ['ended well', 'is-success'],
  warned: ['ended, with a warning', 'is-partial'], failed: ['failed', 'is-failed'], skipped: ['', 'is-quiet'],
}
/** Why it failed: how to mend that stands above the diagram. One that was stopped has an error of
 * its engine's, which says only that it was. */
const why = computed(() => (went.value?.error && props.shown.state === 'failed' ? { code: went.value.error.code, message: went.value.error.message ?? props.issue?.message ?? '' } : null))
const pill = computed(() => {
  const [label, look] = STATES[props.shown.state]
  return { label: label || (props.shown.state === 'skipped' ? props.shown.says : props.run ? '' : 'not run'), look }
})
const bare = (name: string | null) => name?.replace(/^personal:/, '')
/** Its args, but for one that a link beside them names already. */
const args = computed(() => (props.step.args ?? []).filter(({ text }) => ![props.step.reads, props.step.writes, props.step.query].map(bare).includes(text)))
const made = computed(() => (props.run?.dry_run ? undefined : props.run?.writes?.find(({ step }) => step === props.step.id)))
const rows = computed(() => {
  const of = went.value
  if (!of || of.error || of.rows === null) return ''
  return `${number(of.rows)}${of.first_rows === null ? '' : ` (from the first ${number(of.first_rows)} of a source)`}`
})

/** The step at the revision, whose SQL is asked for: what came shows for that one alone. */
const sqlOf = computed(() => JSON.stringify([props.rev, props.step.id, props.step.sql_sha256]))
interface Sql { of: string; said: { sql: string; more: number } | null; failure: Failure | null }
const came = shallowRef<Sql | null>(null)
usePoll<Sql | null>({
  ask: async (signal) => {
    const [of, { id, sql_sha256: sha256 }] = [sqlOf.value, props.step]
    if (!sha256) return null
    const at = inLevel(props.level, 'pipelines', 'pipeline', props.name, 'sql')
    return get<Sql['said']>(at, { rev: props.rev, step: id, sha256 }, signal).then((said) => ({ of, said, failure: null }), (error: unknown) => ({ of, said: null, failure: failureOf(error) }))
  },
  got: (answer) => { came.value = answer },
  every: () => null,
  key: () => sqlOf.value,
})
const sql = computed(() => (came.value?.of === sqlOf.value ? came.value : null))
const text = computed({ get: () => sql.value?.said?.sql ?? '', set: () => undefined }) // it is only read here

const broken = computed(() => (props.told?.verdicts ?? []).filter(({ step, passed, sample }) => step === props.step.id && !passed && sample.rows.length))
const sample = computed(() => props.told?.samples[props.step.id])
const detailOf = (place: number) => props.told?.verdicts.find((one) => one.step === props.step.id && one.place === place)
</script>

<template>
  <div class="row">
    <h2 class="mono">{{ visible(step.id) }}</h2>
    <span class="pill is-quiet">{{ visible(step.op) }}</span>
    <span v-if="pill.label" class="pill" :class="pill.look">{{ pill.label }}</span>
    <span class="grow" />
    <KeyButton act="everything" small @press="emit('all')">Every step</KeyButton>
  </div>
  <ErrorBox v-if="why" :issue="why" />
  <dl>
    <dt>Takes</dt>
    <dd v-if="step.inputs.length" class="row tight"><KeyButton v-for="input in step.inputs" :key="input" alike small class="mono" @press="emit('pick', input)">{{ visible(input) }}</KeyButton></dd>
    <dd v-else>nothing: {{ step.makes && !step.reads ? 'its value is written in it' : 'its rows come from outside' }}</dd>
    <template v-if="step.query"><dt>Query</dt><dd><RouterLink class="mono" :to="openNamed(level, 'query', step.query)">{{ visible(step.query) }}</RouterLink></dd></template>
    <template v-if="step.reads"><dt>Reads</dt><dd><RouterLink class="mono" :to="openNamed(level, 'lake_table', step.reads)">{{ visible(step.reads) }}</RouterLink></dd></template>
    <template v-if="step.makes"><dt>Makes</dt><dd><span class="mono">{{ visible(step.makes) }}</span>, a {{ step.makes.startsWith(':') ? 'variable' : 'table for the steps after it' }}</dd></template>
    <template v-if="step.writes"><dt>Writes</dt><dd><RouterLink class="mono" :to="openNamed(level, 'lake_table', step.writes)">{{ visible(step.writes) }}</RouterLink></dd></template>
    <template v-for="arg in args" :key="arg.name"><dt class="mono">{{ visible(arg.name) }}</dt><dd class="mono">{{ visible(arg.text) }}</dd></template>
    <template v-if="step.args === null"><dt>Args</dt><dd>This toft has no op {{ visible(step.op) }}, so it can’t tell them.</dd></template>
    <template v-if="rows"><dt>Rows</dt><dd>{{ rows }}</dd></template>
    <template v-if="went?.seconds != null"><dt>Took</dt><dd>{{ seconds(went.seconds) }}</dd></template>
    <template v-if="made"><dt>Wrote</dt><dd><RouterLink class="mono" :to="openNamed(level, 'lake_table', made.table)">{{ visible(versionOf(made)) }}</RouterLink></dd></template>
    <template v-else-if="step.writes && run?.dry_run && went && !went.error"><dt>Wrote</dt><dd>nothing: a dry run writes nothing</dd></template>
  </dl>
  <template v-if="step.sql_sha256">
    <h3>SQL</h3>
    <ErrorBox v-if="sql?.failure" :issue="sql.failure" />
    <template v-else-if="sql?.said">
      <SqlEditor :key="sqlOf" v-model="text" :label="`The SQL of step ${visible(step.id)}`" engine="duckdb" read-only />
      <p v-if="sql.said.more" class="muted small">{{ many(sql.said.more, 'more character') }} are not shown.</p>
    </template>
    <p v-else class="muted">Asking for its SQL…</p>
  </template>
  <template v-if="went?.findings.length">
    <h3>Findings</h3>
    <div class="scroll">
      <table class="findings" aria-label="Findings">
        <thead><tr><th scope="col">Rule</th><th scope="col">Type</th><th scope="col">Level</th><th scope="col" class="amount">Violations</th></tr></thead>
        <tbody>
          <tr v-for="finding in went.findings" :key="finding.rule">
            <td>{{ finding.rule }}</td>
            <td>
              <span class="mono">{{ visible(finding.type) }}</span>
              <div v-if="detailOf(finding.rule)?.name" class="muted small">{{ visible(detailOf(finding.rule)?.name ?? '') }}</div>
              <div v-if="detailOf(finding.rule)?.detail" class="muted small">{{ visible(detailOf(finding.rule)?.detail ?? '') }}</div>
            </td>
            <td><span class="pill" :class="finding.level === 'error' ? 'is-failed' : 'is-partial'">{{ visible(finding.level) }}</span></td>
            <td class="amount">{{ finding.violations === null ? 'could not run' : number(finding.violations) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="muted small">{{ step.writes ? `The rules are ${visible(step.writes)}’s contract, kept with the table.` : 'The rules are this step’s own.' }} Rule 1 is the first of them.</p>
  </template>
  <section v-for="one in broken" :key="one.place" class="stack" :aria-label="`Rows that break rule ${one.place}`">
    <h3>Rows that break rule {{ one.place }} <span class="count">{{ one.violations !== null && one.violations > one.sample.rows.length ? `the first ${number(one.sample.rows.length)} of ${number(one.violations)}` : number(one.sample.rows.length) }}</span></h3>
    <SampleRows :label="`Rows that break rule ${one.place}`" :rows="one.sample" :columns="went?.columns" />
  </section>
  <section v-if="sample?.rows.length" class="stack" aria-label="Rows after it">
    <h3>The first {{ many(sample.rows.length, 'row') }} after it</h3>
    <SampleRows label="Rows after it" :rows="sample" :columns="went?.columns" />
  </section>
  <p v-if="broken.length || sample?.rows.length" class="muted small">These rows are in this page alone, until you reload or close it: run history keeps none.</p>
  <template v-if="went?.columns?.length">
    <h3>Columns after it <span class="count">{{ number(went.columns.length) }}</span></h3>
    <ul class="step-columns"><li v-for="column in went.columns" :key="column.name" class="mono">{{ visible(column.name) }} <span class="muted">{{ visible(column.type) }}</span></li></ul>
  </template>
</template>
