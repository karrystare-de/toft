<script setup lang="ts">
// One pipeline: the steps of a revision as a run of it left them, its runs, its revisions, and the
// forms that run it. Looking records no run. Personal's is read-only in a tenant.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { failureOf, get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { copyText } from '../../copy'
import { useFilters } from '../../filters'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { number } from '../lakes/words'
import type { Run as InHistory } from '../runs/shapes'
import { useUsual } from '../runs/usual'
import { runOf, useMine } from './mine'
import RevisionsTab from './RevisionsTab.vue'
import RunBox from './RunBox.vue'
import RunsTab from './RunsTab.vue'
import type { Pipeline, Run, Runs } from './shapes'
import StepsTab from './StepsTab.vue'
import { isRunning, toldOf, warningsOf } from './words'

const props = defineProps<{ level: string; name: string }>()
const router = useRouter()
const levelName = computed(() => visible(labelOf(props.level)))
const personal = computed(() => props.level !== 'personal' && props.name.startsWith('personal:'))
const bare = computed(() => props.name.replace(/^personal:/, ''))
/** The level whose run history has its runs. */
const runsIn = computed(() => (personal.value ? 'personal' : props.level))
const ranIn = computed(() => visible(labelOf(runsIn.value)))
const at = (...path: string[]) => inLevel(props.level, 'pipelines', 'pipeline', props.name, ...path)
const here = computed(() => pageIn(props.level, 'pipelines', props.name))

const NO_STEP = '-' // in the address: every step, though one failed
const { filters, pick, one } = useFilters(['tab', 'rev', 'run', 'step', 'from', 'to'] as const)
const [from, to] = [one('from'), one('to')]
const TABS = ['', 'runs', 'revisions'] as const
const tab = computed(() => TABS.find((each) => each === filters.value.tab) ?? '')
// what had the focus may show no more: its tab has it then, as after a press of the tab
const [box, tabs] = [useTemplateRef('box'), useTemplateRef('tabs')]
watch(tab, () => {
  if (box.value?.contains(document.activeElement)) void nextTick(() => tabs.value?.querySelector<HTMLElement>('[aria-current]')?.focus())
})

// -- its runs ---------------------------------------------------------------------------------

const [FIRST, MORE, MOST] = [20, 50, 1000]
const limit = ref(FIRST)
const listed = shallowRef<Runs | null>(null)
useKept('runs', listed)
/** The call of this page that had ended as the list was asked last: the list has all of its run. */
const listedSince = ref('')
const { failure: noRuns, now: askRuns } = usePoll<{ answer: Runs; since: string } | null>({
  ask: async (signal) => {
    const since = mine.value?.answer?.ended ? mine.value.started : ''
    try {
      return { answer: await get<Runs>(at('runs'), { limit: limit.value }, signal), since }
    } catch (error) {
      if (failureOf(error).code !== 'PIPELINE_NOT_FOUND') throw error
      if (!gone.value) void askPage() // the page says so itself, once
      return null
    }
  },
  got: (said) => {
    if (!said) return
    const { answer, since } = said
    listed.value = answer
    listedSince.value = since
    // one that an address names may be from long ago
    if (filters.value.run && answer.more && limit.value < MOST && !answer.runs.some(({ run_id: id }) => id === filters.value.run)) limit.value = MOST
  },
  every: () => (runs.value.some(isRunning) ? 1000 : 10_000),
  key: () => limit.value,
})
const { mine, begin, failure: untold } = useMine(() => props.level, () => void askRuns())
const mineRun = computed(() => {
  const of = mine.value
  if (!of) return null
  const listing = listedSince.value === of.started ? 'asked' : noRuns.value ? 'lost' : 'asking'
  return runOf(of, of.answer?.run_id ? listed.value?.runs.find(({ run_id: id }) => id === of.answer?.run_id) : undefined, listing)
})
const runs = computed((): Run[] => {
  const [all, own] = [listed.value?.runs ?? [], mineRun.value]
  if (!own) return all
  return all.some(({ run_id: id }) => id === own.run_id) ? all.map((each) => (each.run_id === own.run_id ? own : each)) : [own, ...all]
})
/** The run whose steps show: the one that was picked, else the last of the revision that was, else
 * the last there is something to show of: history has no step of a dry run. */
const picked = computed((): Run | null => {
  const { run: id, rev } = filters.value
  if (id) return runs.value.find((each) => each.run_id === id) ?? null
  if (rev) return runs.value.find((each) => String(each.rev) === rev) ?? null
  return runs.value.find((each) => each.steps) ?? runs.value[0] ?? null
})
/** The address names a run that is none of the pipeline's, or one from before those it can ask for. */
const noSuchRun = computed(() => !!filters.value.run && !!listed.value && !picked.value && (!listed.value.more || limit.value >= MOST))
const isMine = computed(() => !!picked.value && picked.value === mineRun.value)
const answer = computed(() => (isMine.value && mine.value?.answer?.ended ? mine.value.answer : null))

// what run history has of a run that the run index has not: of a dry one, say
const history = shallowRef<InHistory | null>(null)
const lacks = computed(() => (picked.value?.run_id && !picked.value.steps && !answer.value && !isRunning(picked.value) ? picked.value.run_id : null))
usePoll<InHistory | null>({
  ask: async (signal) => (lacks.value ? get<InHistory>(inLevel(runsIn.value, 'runs', lacks.value), {}, signal) : null),
  got: (said) => { history.value = said },
  every: () => null,
  key: () => lacks.value,
})
const inHistory = computed(() => (lacks.value && history.value?.run_id === lacks.value ? history.value : null))
const reported = computed(() => inHistory.value?.result?.report ?? {})
/** The run whose steps show, with what its own history says of it where the list could not. */
const run = computed((): Run | null => {
  const dry = reported.value.dry_run ?? inHistory.value?.params?.dry_run
  return picked.value?.dry_run === null && typeof dry === 'boolean' ? { ...picked.value, dry_run: dry } : picked.value
})
const revInHistory = computed(() => (typeof reported.value.rev === 'number' ? reported.value.rev : null))
const failedInHistory = computed(() => (typeof reported.value.failed === 'string' ? reported.value.failed : null))

// -- the pipeline, at the revision that shows -------------------------------------------------

const page = shallowRef<Pipeline | null>(null)
useKept('pipeline', page)
/** The revision to draw; '' for the latest, whichever that is by now. */
const wanted = computed(() => {
  const rev = filters.value.rev || String(run.value?.rev ?? revInHistory.value ?? '')
  return rev === String(page.value?.latest) ? '' : rev
})
const { failure, now: askPage } = usePoll<Pipeline>({
  ask: (signal) => get(at(), { rev: wanted.value }, signal),
  got: (said) => { page.value = said },
  every: () => 15_000,
  key: () => wanted.value,
  own: 'failure',
})
const gone = computed(() => (failure.value?.code === 'PIPELINE_NOT_FOUND' ? failure.value : null))
/** Whether the page has the revision that is wanted: another one is no place for what the run did. */
const drawn = computed(() => !!page.value && String(page.value.rev) === (wanted.value || String(page.value.latest)))
const settled = computed(() => !!listed.value || !!noRuns.value) // so that the first drawing is not of another revision
useTitle(() => page.value?.name)

const failedIn = computed(() => answer.value?.failed ?? run.value?.steps?.find(({ error }) => error)?.id ?? failedInHistory.value)
const errors = computed(() => answer.value?.errors ?? (run.value?.error ? [run.value.error] : inHistory.value?.result?.errors ?? []))
/** Why the step failed: the run index keeps only the code of it at the step, and the rest at the run. */
const failedWith = computed(() => errors.value[0] ?? null)
const warnings = computed(() => answer.value?.warnings ?? inHistory.value?.result?.warnings ?? (run.value ? warningsOf(run.value) : []))
const usual = useUsual(() => runsIn.value, () => (run.value && isRunning(run.value) ? run.value.run_id : null))
const told = computed(() => toldOf(run.value, { steps: page.value?.steps ?? [], rev: filters.value.rev ? page.value?.rev ?? 0 : 0, level: ranIn.value }, {
  errors: errors.value, warnings: warnings.value, failed: failedIn.value, rows: !!answer.value?.verdicts.some(({ passed, sample }) => !passed && sample.rows.length), usual: usual.value,
}))
const step = computed(() => {
  const picked = filters.value.step || failedIn.value
  return page.value?.steps.some(({ id }) => id === picked) ? picked : null
})
/** What the address says of what is shown: the tabs keep it. */
const shownNow = computed((): Record<string, string> => (filters.value.run ? { run: filters.value.run } : filters.value.rev ? { rev: filters.value.rev } : {}))
const tabsOf = computed(() => (page.value ? [
  ['', 'Steps', number(page.value.steps.length)], ['runs', 'Runs', `${number(runs.value.length)}${listed.value?.more ? '+' : ''}`], ['revisions', 'Revisions', number(page.value.count)],
] as const : []))
const pickStep = (id: string | null) => pick({ step: id ?? (failedIn.value ? NO_STEP : '') })
const showRun = (id: string) => pick({ tab: '', run: id, rev: '', step: '' })

// -- running it -------------------------------------------------------------------------------

/** What a run from here runs: the latest revision, whatever the run that shows had, or the one that was picked. */
const target = computed(() => (/^\d+$/.test(filters.value.rev) ? Number(filters.value.rev) : page.value?.latest ?? 0))
const cannot = computed(() => {
  if (personal.value) return 'Personal’s runs in Personal: open it there'
  if (page.value?.problem && page.value.rev === target.value) return 'Its document can’t be run by this toft'
  return notActive(props.level)
})
const form = ref<'run' | 'dry' | null>(null)
/** Whether the form was opened to see the rows that broke a rule of the run that shows. */
const seeks = ref(false)
function openForm(which: 'run' | 'dry', toSee = false): void {
  seeks.value = toSee
  form.value = which
}
/** The most rows that run read of one source: a dry run of fewer may not come to the bad ones. */
const rowsRead = computed(() => {
  const given = inHistory.value?.params?.rows
  const sources = page.value?.steps.filter(({ inputs }) => !inputs.length).map(({ id }) => run.value?.steps?.find((went) => went.id === id)?.rows ?? 0) ?? []
  return Math.max(typeof given === 'number' ? given : 0, ...sources)
})
function started(id: string, rev: number): void {
  const dry = form.value === 'dry'
  form.value = null
  begin(id, dry, rev)
  tell(`Started ${dry ? 'a dry run' : 'a run'} of ${props.name}.`)
  void pick({ tab: '', run: '', rev: '', step: '' })
}
// its address is of that run, once it is known which it is
watch(() => mine.value?.answer?.run_id, (id) => {
  if (id && !filters.value.run && !filters.value.rev && isMine.value) void pick({ run: id }, 'replace')
})
const openRun = () => run.value && router.push(pageIn(runsIn.value, 'runs', run.value.run_id))
const COPY = computed(() => `p = toft.pipeline.load("${props.name}")\np.name = "${bare.value}"\np.save()`)
async function copyLines(): Promise<void> {
  if (await attempt(() => copyText(COPY.value, 'the lines'))) tell('Copied the lines: they work in a notebook of this level.')
}
</script>

<template>
  <section ref="box" class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'pipelines')">Pipelines</RouterLink><span>›</span><span class="mono">{{ visible(name) }}</span>
    </div>
    <EmptyState v-if="gone" title="This pipeline is not here any more">
      <span>It was renamed, archived or superseded, or it is of another level. {{ visible(gone.hint ?? '') }}</span>
      <span class="row">
        <RouterLink class="button" :to="pageIn(level, 'pipelines')">See the pipelines of {{ levelName }}</RouterLink>
        <RouterLink v-if="page" class="button" :to="pageIn(level, 'artifacts', page.id)">Its artifact page</RouterLink>
      </span>
    </EmptyState>
    <div v-else-if="failure" class="stack">
      <ErrorBox :issue="failure" />
      <div v-if="filters.rev"><RouterLink :to="here">Show its latest revision</RouterLink></div>
    </div>
    <template v-if="page && !gone">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ levelName }}.</b> It runs and is changed at the Personal level. To have one of your own here, save it under a name of this level, in a notebook: its steps then read and write the tables that {{ levelName }} has by those names.</span>
        <RouterLink class="button" :to="pageIn('personal', 'pipelines', bare)">Open in Personal</RouterLink>
        <KeyButton keys="Alt+C" @press="copyLines">Copy the lines that do</KeyButton>
        <KeyButton keys="Alt+U" unavailable="Not built yet: take a copy of it into this level">Use here</KeyButton>
      </div>
      <div class="row">
        <div class="stack grow query-head">
          <div class="row">
            <LevelDot :personal="personal || level === 'personal'" :read-only="personal" />
            <h1 class="mono">{{ visible(page.name) }}</h1>
            <span class="pill is-quiet">pipeline</span>
            <span class="pill is-quiet">rev {{ page.latest }}</span>
          </div>
          <p v-if="page.description" class="muted">{{ visible(page.description) }}</p>
          <p class="small"><RouterLink :to="pageIn(level, 'artifacts', page.id)">Its artifact page</RouterLink> <span class="muted">has its tags and links{{ personal ? '' : ', and archives it' }}.</span></p>
        </div>
        <KeyButton keys="Alt+I" :unavailable="cannot" @press="openForm('dry')">Dry run{{ filters.rev ? ` rev ${target}` : '' }}</KeyButton>
        <KeyButton keys="Alt+R" look="main" :unavailable="cannot" @press="openForm('run')">Run{{ filters.rev ? ` rev ${target}` : '' }}</KeyButton>
      </div>
      <div ref="tabs" class="tabs">
        <RouterLink v-for="[which, label, count] in tabsOf" :key="which" v-slot="{ href, navigate }" custom :to="withQuery(here, { ...(which ? { tab: which } : {}), ...shownNow })">
          <a :href="href" :aria-current="tab === which ? 'page' : undefined" @click="navigate">{{ label }} <span class="count">{{ count }}</span></a>
        </RouterLink>
      </div>
      <ErrorBox v-if="page.problem" :issue="page.problem" />
      <template v-if="tab === ''">
        <p v-if="filters.rev || page.rev !== page.latest" class="small">
          This is rev {{ filters.rev || page.rev }}; rev {{ page.latest }} is the latest{{ filters.rev ? '' : ', and what Run runs' }}. <RouterLink :to="withQuery(here, { rev: page.latest })">Draw rev {{ page.latest }}</RouterLink>
        </p>
        <ErrorBox v-if="untold && isMine" :issue="untold" />
        <EmptyState v-if="noSuchRun" title="This run is not among those of the pipeline">
          <span>It is of another pipeline, or from before its last {{ number(MOST) }} runs.</span>
          <span class="row"><RouterLink class="button" :to="here">Show the last run</RouterLink><RouterLink class="button" :to="pageIn(runsIn, 'runs', filters.run)">Open the run</RouterLink></span>
        </EmptyState>
        <StepsTab
          v-else-if="drawn && settled" :level="level" :pipeline="page" :runs="runs" :older="!!listed?.more" :to-runs="withQuery(here, { tab: 'runs', ...shownNow })" :run="run" :told="told" :answer="answer" :issue="failedWith"
          :failed="failedIn" :step="step" :can-run="!cannot" :logs="!personal" @show="showRun" @pick="pickStep" @open="openRun" @dry="openForm('dry', true)"
        />
        <p v-else-if="!failure" class="muted" role="status">{{ settled && wanted ? `Asking for rev ${visible(wanted)}…` : 'Asking for its runs…' }}</p>
      </template>
      <RunsTab v-else-if="tab === 'runs'" :level-name="ranIn" :runs-in="runsIn" :runs="runs" :more="!!listed?.more && limit < MOST" @show="showRun" @older="limit = Math.min(MOST, limit + MORE)" />
      <RevisionsTab v-else v-model:from="from" v-model:to="to" :level="level" :name="name" :count="page.count" :latest="page.latest" @compare="(a, b) => pick({ from: a, to: b })" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for the pipeline…</p>
    <!-- it stays though the pipeline is gone: what is typed in it is the reader's -->
    <RunBox v-if="form && page" :level="level" :pipeline="page" :rev="target" :dry="form === 'dry'" :seeks="seeks" :read="rowsRead" :going="runs.some((each) => isRunning(each) && !each.dry_run)" @started="started" @cancel="form = null" />
  </section>
</template>
