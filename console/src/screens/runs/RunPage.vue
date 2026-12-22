<script setup lang="ts">
// One run: what it was given, what came of it, what it touched, and its log.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import ValueTable from '../../components/ValueTable.vue'
import WarningList from '../../components/WarningList.vue'
import { pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { ranIn } from './filters'
import RunLog from './RunLog.vue'
import StartedFrom from './StartedFrom.vue'
import type { Run } from './shapes'

const props = defineProps<{ level: string; runId: string }>()
const run = shallowRef<Run | null>(null)
useKept('run', run)
const { failure, now } = usePoll<Run>({
  ask: (signal) => get(inLevel(props.level, 'runs', props.runId), {}, signal),
  got: (answer) => { run.value = answer },
  every: () => (!run.value || run.value.status === 'running' ? 2000 : null),
})
useTitle(() => run.value?.operation)

const running = computed(() => run.value?.status === 'running')
const report = computed(() => run.value?.result?.report ?? {})
const errors = computed(() => run.value?.result?.errors ?? [])
const summary = computed(() => {
  const of = run.value
  if (!of) return []
  return [
    ['Run', of.run_id],
    ['Module', of.module],
    ['Tenant', of.level === 'personal' ? 'personal' : (of.tenant ?? '–')],
    ['Started', wholeMoment(of.started_at)],
    ['Ended', of.finished_at ? wholeMoment(of.finished_at) : '–'],
    ['Took', of.duration ?? '–'],
    ['Runs in', ranIn(of)],
    ['Environment', of.environment ?? '–'],
  ].map(([name, value]) => [name, visible(String(value))])
})

const asking = ref(false)
async function cancel(): Promise<void> {
  asking.value = false
  const operation = run.value?.operation
  const done = await attempt(() => post(inLevel(props.level, 'runs', props.runId, 'cancel')))
  if (done) changed(`Cancelled ${operation}.`)
  await now()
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
          <h1 class="mono">{{ visible(run.operation) }}</h1>
          <span v-if="run.about" class="muted">{{ visible(run.about) }}</span>
          <StatusPill :status="run.status" />
        </div>
        <KeyButton v-if="running && run.job" keys="Alt+C" look="danger" @press="asking = true">Cancel job</KeyButton>
        <KeyButton keys="Alt+R" unavailable="Not built yet: run it again">Re-run</KeyButton>
        <KeyButton keys="Alt+P" unavailable="Not built yet: save its params as a preset">Save as preset</KeyButton>
        <KeyButton keys="Alt+G" unavailable="Not built yet: copy it as a toft command">Copy as command</KeyButton>
      </div>
      <ConfirmBox
        v-if="asking && running" danger :title="`Cancel ${visible(run.operation)}?`" keep="Keep running" act="Cancel job"
        @keep="asking = false" @act="cancel"
      >
        <span>Its worker is told to stop, then ended, and the run is recorded as cancelled. What it wrote before stays.</span>
      </ConfirmBox>
      <WarningList :warnings="run.warnings ?? []" />
      <div class="cards">
        <section class="card" aria-label="Summary">
          <h2>Summary</h2>
          <dl>
            <template v-for="[name, value] in summary" :key="name"><dt>{{ name }}</dt><dd>{{ value }}</dd></template>
            <dt>Started from</dt><dd><StartedFrom :of="run" /></dd>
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
        </section>
        <section class="card" aria-label="Result">
          <h2>Result</h2>
          <p v-if="running">
            Running for {{ visible(run.duration ?? '') }}.
            <template v-if="run.job">The result arrives when the job ends; follow the log below.</template>
            <template v-else>It runs in main: stop it where it was started (Ctrl-C, or the notebook's stop button).</template>
          </p>
          <ErrorBox v-for="(issue, at) in errors" :key="at" :issue="issue" />
          <ValueTable v-if="Object.keys(report).length" :values="report" />
          <span v-else-if="!running && !errors.length" class="muted">
            {{ run.result ? 'It reported nothing.' : 'It ended without a result.' }}
          </span>
          <WarningList :warnings="run.result?.warnings ?? []" />
        </section>
      </div>
      <div class="cards">
        <section class="card double" aria-label="Child runs">
          <h2>Child runs</h2>
          <div v-if="run.children.length" class="scroll">
            <table>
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
              <RouterLink v-if="artifact.name !== null" :to="pageIn(level, 'artifacts', artifact.id)">{{ visible(artifact.name) }}</RouterLink>
              <template v-else>{{ visible(artifact.id) }}</template>
              <span v-if="artifact.read_only" class="muted">personal, read-only</span>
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
