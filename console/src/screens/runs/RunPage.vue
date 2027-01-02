<script setup lang="ts">
// One run: what it was given, what came of it, what it touched, and its log.
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { failureOf, get, inLevel, type Issue } from '../../api'
import { besidesReport, hadRows } from '../../brokenrows'
import DayWords from '../../components/DayWords.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageTitle from '../../components/PageTitle.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimedWords from '../../components/TimedWords.vue'
import ValueTable from '../../components/ValueTable.vue'
import WarningList from '../../components/WarningList.vue'
import { runKey, useClaims } from '../../following'
import { notActive, pageIn } from '../../levels'
import { nextAct, tellFailure } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { timed } from '../../time'
import { useTitle } from '../../title'
import { undoRun } from '../../undoing'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import MakeTask from '../inbox/MakeTask.vue'
import { useAnswer } from '../search/answer'
import CallResult from '../search/CallResult.vue'
import { cannotRerun, copyCommand, nameFor, saidSaved, shortId, useRerun } from './again'
import { cancelRun } from './cancel'
import CancelBox from './CancelBox.vue'
import { ranIn } from './filters'
import RerunRun from './RerunRun.vue'
import RowsAgain from './RowsAgain.vue'
import RunLog from './RunLog.vue'
import SavePreset from './SavePreset.vue'
import StartedFrom from './StartedFrom.vue'
import type { Command, Run } from './shapes'
import { usuallyTakes } from './usual'

const props = defineProps<{ level: string; runId: string }>()
const router = useRouter()
const run = shallowRef<Run | null>(null)
useKept('run', run)
const { failure, now } = usePoll<Run>({
  ask: (signal) => get(inLevel(props.level, 'runs', props.runId), {}, signal),
  got: (answer) => { run.value = answer },
  // one whose change can be taken back asks on: that ends after the hour, or in another tab
  every: () => (!run.value || run.value.status === 'running' ? 2000 : run.value.undo ? 60_000 : null),
})
useTitle(() => run.value?.operation)
useClaims(() => [runKey(props.runId)]) // the page says how it ended

const running = computed(() => run.value?.status === 'running')
const report = computed(() => run.value?.result?.report ?? {})
const errors = computed(() => run.value?.result?.errors ?? [])
const warnings = computed(() => run.value?.result?.warnings ?? [])
const lostRows = computed(() => [...errors.value, ...warnings.value].some(hadRows))
/** The page says how to see the rows, but of a write: the report of the code that made it has them. */
const said = (issue: Issue): Issue => (run.value?.operation === 'dataset.write' ? issue : besidesReport(issue))
const { call: checking, now: checked, lost: notChecked, begin: checks } = useAnswer(() => props.level)
const summary = computed(() => {
  const of = run.value
  if (!of) return []
  return [
    ['Run', of.run_id],
    ['Module', of.module],
    ['Tenant', of.level === 'personal' ? 'personal' : (of.tenant ?? '–')],
    ['Started', timed(of.started_at)],
    ['Ended', timed(of.finished_at)],
    ['Took', of.duration ?? '–'],
    ['Runs in', ranIn(of)],
    ['Environment', of.environment ?? '–'],
  ].map(([name, value]) => [name, visible(String(value))])
})

/** What a capture about it calls it: a pipeline by its name alone, all else by the operation too. */
const calledSo = computed(() => {
  const { operation = '', about } = run.value ?? {}
  return about ? (operation === 'pipeline.run' ? about : `${operation} ${about}`) : operation
})
/** What a task about it says to begin with: of one that failed, that; of a pipeline's, in which step too. */
const toLookAt = computed(() => {
  if (run.value?.status !== 'failed') return ''
  const { failed } = report.value
  return `See why ${calledSo.value} failed${typeof failed === 'string' ? ` in step ${failed}` : ''}`
})

const asking = ref(false)
const cancelling = computed(() => (run.value?.job ? 'Cancel job' : 'Cancel run'))
async function cancel(): Promise<void> {
  asking.value = false
  const { level, runId } = props
  await cancelRun(level, runId, nextAct('Re-run', () => (gone ? router.push(pageIn(level, 'runs', runId)) : rerun(runId))))
  await now()
}

let gone = false // the reader went on: a notice's button takes them back first
onBeforeUnmount(() => { gone = true })
const { of, changes, busy, start: rerun, done: rerunDone } = useRerun()
const archived = computed(() => notActive(props.level))
/** Why nothing makes the call again, from a preset or a command either: history has a tenant command
 * only to say that it was made. */
const never = computed(() => (run.value?.module === 'tenant' ? run.value.no_rerun ?? null : null))
const cannot = computed(() => {
  const { status = '', no_rerun, parent_run_id: parent = null } = run.value ?? {}
  return (running.value ? null : no_rerun) ?? cannotRerun({ status, parent }) ?? busy.value
})

const undoing = ref(false)
async function undo({ run_id, operation, about, started_at, finished_at }: Run): Promise<void> {
  undoing.value = true
  await undoRun({ level: props.level, run_id, operation, at: finished_at ?? started_at, undoable: true }, about, now)
  undoing.value = false
}

const saving = ref(false)

const copying = ref(false)
async function copy(): Promise<void> {
  if (copying.value) return
  copying.value = true
  try {
    await copyCommand(props.level, await get<Command>(inLevel(props.level, 'runs', props.runId, 'command')))
  } catch (error) {
    tellFailure(failureOf(error))
  } finally {
    copying.value = false
  }
}
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'runs')">Runs and jobs</RouterLink><span>›</span>
      <template v-if="run?.parent_run_id">
        <RouterLink :to="pageIn(level, 'runs', run.parent_run_id)">the run it is part of</RouterLink><span>›</span>
      </template>
      <span class="mono">run {{ visible(runId) }}</span>
    </div>
    <template v-if="run">
      <div class="row">
        <div class="row grow">
          <PageTitle class="mono">{{ visible(run.operation) }}</PageTitle>
          <span v-if="run.about" class="muted">{{ visible(run.about) }}</span>
          <StatusPill :status="run.status" />
        </div>
        <KeyButton v-if="running && run.can_cancel" act="stop" look="danger" @press="asking = true">{{ cancelling }}</KeyButton>
        <KeyButton v-if="run.undo" alike :unavailable="archived ?? (undoing ? 'It is being taken back' : null)" @press="undo(run)">Undo</KeyButton>
        <KeyButton act="run" look="main" :unavailable="cannot" @press="rerun(runId)">Re-run</KeyButton>
        <KeyButton alike :unavailable="cannot" @press="rerun(runId, true)">Change and run again</KeyButton>
        <KeyButton act="savePreset" :unavailable="never ?? archived" @press="saving = true">Save as preset</KeyButton>
        <KeyButton act="copyCall" :unavailable="never ?? (copying ? 'It is being copied' : null)" @press="copy">Copy as command</KeyButton>
        <MakeTask :level="level" :about="{ id: `run:${run.run_id}`, what: 'run', name: calledSo }" :text="toLookAt" />
      </div>
      <RerunRun v-if="of" :level="level" :run-id="of" :changed="changes" @done="rerunDone" />
      <SavePreset
        v-if="saving" :level="level" title="Save as preset" :called="nameFor(run.operation, run.about)" :operation="run.operation" :params="run.params ?? {}" :asks="run.asks_for" :from="{ run_id: run.run_id }"
        :saved="(preset) => saidSaved(level, preset)" @cancel="saving = false"
      />
      <CancelBox v-if="asking && running" :of="run.operation" :job="run.job" @keep="asking = false" @act="cancel" />
      <div class="cards">
        <section class="card" aria-label="Summary">
          <h2>Summary</h2>
          <dl>
            <template v-for="[name, value] in summary" :key="name"><dt>{{ name }}</dt><dd><TimedWords :text="value ?? ''" exact /></dd></template>
            <dt>Started from</dt>
            <dd>
              <StartedFrom :of="run" />
              <template v-if="run.rerun_of"> · re-run of <RouterLink class="mono" :to="pageIn(level, 'runs', run.rerun_of)">{{ visible(shortId(run.rerun_of)) }}</RouterLink></template>
            </dd>
            <dt>Session</dt>
            <dd>
              <RouterLink v-if="run.session_id" :to="pageIn(level, 'sessions')">{{ visible(run.session_id) }}</RouterLink>
              <template v-else>none</template>
            </dd>
          </dl>
        </section>
        <section class="card" aria-label="Params">
          <h2>Params <span class="muted small">sanitized before it was kept</span></h2>
          <ValueTable v-if="run.params && Object.keys(run.params).length" :values="run.params" />
          <span v-else class="muted">It took none.</span>
          <p v-if="run.dates.length" class="small">Its date words: <DayWords :dates="run.dates" />.</p>
          <p v-if="run.no_rerun" class="muted small">{{ visible(run.no_rerun) }}</p>
          <p v-else-if="run.asks_for.length" class="muted small">Re-run asks for what the record dropped, in a form, before it starts.</p>
        </section>
        <section class="card" aria-label="Result">
          <h2>Result</h2>
          <p v-if="running">
            {{ run.duration ? `Running for ${visible(run.duration)}.` : 'It runs.' }} {{ usuallyTakes(run.usually_takes) }}
            <template v-if="run.job">The result arrives when the job ends; follow the log below.</template>
            <template v-else-if="run.can_cancel">It waits for a program: follow the log below.</template>
            <template v-else>It runs in main: stop it where it was started (Ctrl-C, or the notebook's stop button).</template>
          </p>
          <template v-if="running && run.progress">
            <p class="small">So far:</p>
            <ValueTable :values="run.progress" />
          </template>
          <ErrorBox v-for="(issue, at) in errors" :key="at" :issue="said(issue)" />
          <ValueTable v-if="Object.keys(report).length" :values="report" />
          <span v-else-if="!running && !errors.length" class="muted">
            {{ run.result ? 'It reported nothing.' : 'It ended without a result.' }}
          </span>
          <WarningList :warnings="warnings.map(said)" />
          <RowsAgain v-if="lostRows" :level="level" :run="run" @started="checks" />
        </section>
      </div>
      <CallResult v-if="checking" :level="level" :operation="run.operation" :started="checked" :lost="notChecked" title="Checked again" />
      <div class="cards">
        <section class="card double" aria-label="Child runs">
          <h2>Child runs</h2>
          <div v-if="run.children.length" class="scroll">
            <table aria-label="Child runs">
              <thead><tr><th scope="col">Status</th><th scope="col">Operation</th><th scope="col">Runs in</th><th scope="col">Took</th></tr></thead>
              <tbody>
                <tr v-for="child in run.children" :key="child.run_id">
                  <td><StatusPill :status="child.status" /></td>
                  <td>
                    <RouterLink class="mono strong" :to="pageIn(level, 'runs', child.run_id)">{{ visible(child.operation) }}</RouterLink>
                    <div v-if="child.about" class="muted under">{{ visible(child.about) }}</div>
                  </td>
                  <td>{{ visible(ranIn(child)) }}</td>
                  <td>{{ visible(child.duration ?? '–') }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <span v-else class="muted">No child runs. This operation made no calls of its own.</span>
        </section>
        <section class="card" aria-label="Artifacts it touched">
          <h2>Artifacts it touched</h2>
          <div v-if="run.artifacts.length" class="row tight">
            <span v-for="artifact in run.artifacts" :key="artifact.id" class="chip" data-artifact>
              <span class="muted">{{ visible(artifact.type ?? 'artifact') }}</span>
              <RouterLink v-if="artifact.name !== null" :to="openIn(level, artifact)">{{ visible(artifact.name) }}</RouterLink>
              <template v-else>{{ visible(artifact.id) }}</template>
              <LevelDot v-if="artifact.read_only" personal />
              <span v-else-if="artifact.name === null" class="muted">gone</span>
            </span>
          </div>
          <span v-else class="muted">None.</span>
        </section>
      </div>
      <RunLog :level="level" :run-id="runId" :running="running" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for the run…</p>
  </section>
</template>
