<script setup lang="ts">
// The steps of a revision, as one run left them: which run, how it went, the diagram, and beside it
// every step or the one that is picked.
import { computed, ref, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { Issue } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import StatusDot from '../../components/StatusDot.vue'
import TimeOf from '../../components/TimeOf.vue'
import { statusLabel } from '../../status'
import { number, visible } from '../../text'
import RunLog from '../runs/RunLog.vue'
import { gives } from './layout'
import type { Answer, Pipeline, Run } from './shapes'
import StepCard from './StepCard.vue'
import StepDiagram from './StepDiagram.vue'
import ToldCard from './ToldCard.vue'
import { brokenIn, isRunning, seconds, stepsOf, type Told } from './words'

const props = defineProps<{
  level: string
  pipeline: Pipeline
  runs: readonly Run[]
  /** Whether there are runs from before those. */
  older: boolean
  toRuns: string
  run: Run | null
  told: Told
  /** What the run told this page alone. */
  answer: Answer | null
  /** The step it failed in, of a run whose steps nobody kept. */
  failed: string | null
  /** Why it did. */
  issue: Issue | null
  /** The step that is picked. */
  step: string | null
  canRun: boolean
  /** Where the run's log can be read: not in a tenant, of a run of Personal's. */
  logs: boolean
}>()
const emit = defineEmits<{ show: [run: string]; pick: [step: string | null]; open: []; dry: [] }>()

const CHIPS = 5
const isShown = ({ run_id: id }: Run): boolean => id === props.run?.run_id
const chips = computed(() => {
  const last = props.runs.slice(0, CHIPS)
  return props.run && !last.some(isShown) ? [...last, props.run] : last
})
const saidOf = ({ dry_run: dry, status }: Run) => (dry ? (status === 'success' ? 'dry run' : `dry run, ${statusLabel(status)}`) : statusLabel(status))
const shown = computed(() => stepsOf(props.pipeline.steps, props.run, props.failed))
const one = computed(() => props.pipeline.steps.find(({ id }) => id === props.step))
/** The step that is picked by an input of another: its id, or the temporary table it makes. */
const idOf = (input: string): string => props.pipeline.steps.find((step) => gives(step, input))?.id ?? input
const hasResults = computed(() => !!props.run?.steps?.length)
const does = (id: string) => {
  const of = props.pipeline.steps.find((step) => step.id === id)
  return (of?.args ?? []).map(({ name, text }) => `${name}: ${text}`).join('; ') || (of?.sql_sha256 ? 'its SQL' : '')
}
const found = (id: string) => visible(shown.value.get(id)?.found || (shown.value.get(id)?.state === 'running' ? 'running' : ''))
const went = (id: string) => props.run?.steps?.find((step) => step.id === id)
function rows(id: string): string {
  const { error, rows: made } = went(id) ?? {}
  return error ? 'none' : typeof made === 'number' ? number(made) : ''
}
const took = (id: string) => { const of = went(id)?.seconds; return of == null ? '' : seconds(of) }

/** The rows that break a rule are those of a step: of the one that is picked, or else of the first
 * that has some. Its card shows them once the address says that it is picked. */
const broken = computed(() => brokenIn(props.answer))
const card = useTemplateRef('card')
const seeks = ref(false)
function toBroken(): void {
  const of = broken.value.find(({ step }) => step === props.step) ?? broken.value[0]
  if (!of) return
  if (of.step === props.step) return card.value?.toBroken()
  seeks.value = true
  emit('pick', of.step)
}
watch(() => props.step, () => {
  if (seeks.value) card.value?.toBroken()
  seeks.value = false
}, { flush: 'post' })
</script>

<template>
  <div class="stack">
    <div v-if="chips.length" class="row tight run-chips" role="group" aria-label="Which run to show">
      <KeyButton v-for="each in chips" :key="each.run_id" alike look="chip" :current="isShown(each)" @press="emit('show', each.run_id)">
        <StatusDot :status="each.dry_run && each.status === 'success' ? 'dry_run' : each.status" /><TimeOf :at="each.started_at" /><span class="count">{{ visible(saidOf(each)) }}</span>
      </KeyButton>
      <RouterLink v-if="older || runs.length > chips.length" class="small" :to="toRuns">Older runs</RouterLink>
    </div>
    <ToldCard :level="level" :told="told" :opens="!!run?.run_id" :runs="canRun" :broken="broken.length" @open="emit('open')" @more="emit('dry')" @rows="toBroken" />
    <div class="steps-side">
      <section class="card" aria-label="Steps">
        <div class="row tight"><h2>Steps</h2><span class="muted small">rev {{ pipeline.rev }}, as saved</span></div>
        <p v-if="!pipeline.steps.length" class="muted">Its document can’t be read.</p>
        <StepDiagram v-else :steps="pipeline.steps" :shown="shown" :picked="step" @pick="emit('pick', $event === step ? null : $event)" />
      </section>
      <section class="card step-card" :aria-label="one ? `Step ${visible(one.id)}` : 'Every step'">
        <StepCard
          v-if="one" ref="card" :level="level" :name="pipeline.name" :rev="pipeline.rev" :step="one" :shown="shown.get(one.id) ?? { state: 'waiting', says: '', more: '', found: '' }" :run="run" :told="answer" :issue="one.id === failed ? issue : null"
          @pick="emit('pick', idOf($event))" @all="emit('pick', null)"
        />
        <template v-else>
          <div class="row tight"><h2>Every step</h2><span class="muted small">pick one here or in the diagram to see all of it</span></div>
          <div class="scroll">
            <table v-if="hasResults" class="every-step" aria-label="Every step">
              <thead><tr><th scope="col">Step</th><th scope="col" class="amount">Rows</th><th scope="col" class="amount">Took</th><th scope="col">Findings</th></tr></thead>
              <tbody>
                <tr v-for="each in pipeline.steps" :key="each.id">
                  <td><KeyButton alike look="head" class="mono" @press="emit('pick', each.id)">{{ visible(each.id) }}</KeyButton> <span class="muted small">{{ visible(each.op) }}</span><div class="small found-under" :class="`went-${shown.get(each.id)?.state}`">{{ found(each.id) }}</div></td>
                  <td class="amount">{{ rows(each.id) }}</td>
                  <td class="amount">{{ took(each.id) }}</td>
                  <td class="small" :class="`went-${shown.get(each.id)?.state}`">{{ found(each.id) }}</td>
                </tr>
              </tbody>
            </table>
            <table v-else class="what-steps" aria-label="Every step">
              <thead><tr><th scope="col">Step</th><th scope="col">What it does</th></tr></thead>
              <tbody>
                <tr v-for="each in pipeline.steps" :key="each.id">
                  <td><KeyButton alike look="head" class="mono" @press="emit('pick', each.id)">{{ visible(each.id) }}</KeyButton> <span class="muted small">{{ visible(each.op) }}</span></td>
                  <td class="mono"><div class="clamped">{{ visible(does(each.id)) }}</div></td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </section>
    </div>
    <RunLog v-if="logs && run?.run_id && isRunning(run)" :key="run.run_id" :level="level" :run-id="run.run_id" running />
  </div>
</template>
