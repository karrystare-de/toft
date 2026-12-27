<script setup lang="ts">
// One runtime: its definition, what is installed in it, its last runs, what the doctor finds wrong
// with it, and what changes it. Looking makes nothing ready, and records no run.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import WarningList from '../../components/WarningList.vue'
import { notActive, pageIn, withQuery } from '../../levels'
import { usePoll } from '../../poll'
import { inWords, visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { openNamed } from '../artifacts/address'
import { useCalls } from '../calls/calls'
import CallsCard from '../calls/CallsCard.vue'
import OperationBox from '../calls/OperationBox.vue'
import { many } from '../lakes/words'
import CallBox from '../search/CallBox.vue'
import { useLeft } from '../search/left'
import FindingCard from '../storage/FindingCard.vue'
import type { Fix } from '../storage/shapes'
import type { Runtime, Sizes } from './shapes'
import { canonical, expiresOf, isStale, LOOKS, madeOf, sizeOf, statusOf, toldOf, usedOf } from './words'
import { type Would, wouldOf } from './would'
import WouldBox from './WouldBox.vue'

const props = defineProps<{ level: string; name: string }>()
const page = shallowRef<Runtime | null>(null)
useKept('runtime', page)
const { failure, warnings, now } = usePoll<Runtime>({
  ask: (signal) => get(inLevel(props.level, 'runtimes', 'runtime', props.name), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => 15_000,
  whenShown: true,
  own: 'all',
})
const gone = computed(() => (failure.value?.code === 'RUNTIME_NOT_FOUND' ? failure.value : null))
useTitle(() => page.value?.name)
const sizes = shallowRef<Sizes | null>(null)
useKept('sizes', sizes)
const { now: count } = usePoll<Sizes>({
  ask: (signal) => get(inLevel(props.level, 'runtimes', 'sizes'), {}, signal),
  got: (answer) => { sizes.value = answer },
  every: () => (sizes.value?.left ? 1500 : 60_000),
})
const calls = useCalls({ level: props.level, module: 'runtimes', name: props.name }, () => {
  void now()
  void count()
})
const closed = computed(() => notActive(props.level))
const why = (operation: string) => closed.value ?? calls.busy(operation)
/** The one that changes it now: a second would only wait for the first, and may give up. */
const changing = computed(() => {
  const one = calls.going.value.find(({ operation }) => !['runtimes.doctor', 'runtimes.test'].includes(operation))
  return one ? `${one.says} goes on: wait for it` : null // no change of a runtime is ended halfway
})
const whyChange = (operation: string) => why(operation) ?? changing.value

const FORMS = {
  'runtimes.install': { title: 'Install into', does: 'Install', says: 'Install', shown: ['features', 'kit', 'package'], about: 'Name features of the plugins, a kit, or a plain package. They are fetched into the package store first, then installed from it.' },
  'runtimes.uninstall': { title: 'Uninstall from', does: 'Uninstall', says: 'Uninstall', shown: ['features', 'kit', 'package'], about: 'Name what to take out: calls that need it no longer run in this runtime.' },
  'runtimes.test': { title: 'Test a plugin in', does: 'Run its tests', says: 'Test a plugin', shown: [], about: 'Runs the plugin’s own tests in this runtime. No change of the runtime starts meanwhile.' },
} as const
const form = ref<keyof typeof FORMS | null>(null)
const keeps = computed(() => useLeft(props.level, ['runtimes', props.name, form.value ?? '']))
function started(id: string): void {
  if (!form.value) return
  const kept = keeps.value
  calls.follow(id, form.value, FORMS[form.value].says, () => kept.drop())
  form.value = null
}
const would = shallowRef<Would | null>(null)
const fixing = shallowRef<Fix | null>(null)
function fixIt(fix: Fix): void {
  would.value = wouldOf(fix)
  if (!would.value) fixing.value = fix
}
const doctor = () => void calls.begin('runtimes.doctor', { name: props.name }, 'Doctor')

/** The versions that pin what no lock pins, by the package's name: as the doctor's own fix has them. */
const pins = computed(() => {
  const fix = page.value?.findings.find(({ code }) => code === 'RUNTIME_UNPINNED')?.fixes.find(({ operation }) => operation === 'runtimes.install')
  const specs = fix && !fix.fill.length && Array.isArray(fix.values?.package) ? fix.values.package : []
  return new Map(specs.map((spec) => [canonical(spec), spec]))
})
const loose = computed(() => new Set((page.value?.packages ?? []).filter(({ lock }) => lock === 'not pinned').map((one) => canonical(one.package))))
const pin = (spec: string) => void calls.begin('runtimes.install', { name: props.name, package: [spec] }, `Pin ${spec}`)
const byHand = computed(() => new Set((page.value?.packages ?? []).map((one) => canonical(one.package))))

const inUse = computed(() => (page.value?.recent_runs ?? []).filter(({ status }) => status === 'running').length)
const note = computed(() => {
  const { value: of } = page
  if (!of) return ''
  const status = statusOf(of)
  if (status === 'building') return 'It is being built: what the package store lacks is fetched, then installed from it. Calls wait for it.'
  if (status === 'broken') return `Its last change failed${of.last_error_code ? ` (${of.last_error_code})` : ''}: its next use builds it again first. When the package store lacks something, reach the index, or fill the store, then reset it.`
  if (status === 'expired') return 'It is past its expiry. What to do about it is under Doctor.'
  return isStale(of) ? 'It is stale: toft’s checkout changed since it was built, so its next use brings it up to date first.' : ''
})
const NAMES: Record<string, string> = { ready: '', building: 'is-building', broken: 'is-broken' }
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'runtimes')">Runtimes</RouterLink><span>›</span><span class="mono">{{ visible(name) }}</span></div>
    <EmptyState v-if="gone" title="This runtime is not here">
      <span><SaidWords :text="gone.message" />. It may have been removed, or be of another level.</span>
      <RouterLink class="button" :to="pageIn(level, 'runtimes')">See the runtimes</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="page && !gone">
      <div class="row" data-del>
        <div class="stack grow query-head">
          <div class="row">
            <h1 class="mono">{{ visible(page.name) }}</h1>
            <span class="pill" :class="LOOKS[statusOf(page)]">{{ inWords(statusOf(page)) }}</span>
            <span v-if="isStale(page)" class="pill is-partial">stale</span>
          </div>
          <p class="muted">
            <template v-if="page.owner?.state === 'open'">made for the pipeline <RouterLink class="mono" :to="openNamed(level, 'pipeline', page.owner.name)">{{ visible(page.owner.name) }}</RouterLink></template>
            <template v-else>{{ visible(madeOf(page)) }}</template>
            · {{ sizeOf(sizes?.runtimes[page.scope], sizes?.left ?? 1) }} · last used <span :title="wholeMoment(page.last_used_at)">{{ usedOf(page) }}</span> · expires <span :title="page.expires_at ? wholeMoment(page.expires_at) : undefined">{{ expiresOf(page) }}</span>
          </p>
        </div>
        <KeyButton act="install" :unavailable="whyChange('runtimes.install')" @press="form = 'runtimes.install'">Install…</KeyButton>
        <KeyButton alike :unavailable="whyChange('runtimes.uninstall')" @press="form = 'runtimes.uninstall'">Uninstall…</KeyButton>
        <KeyButton act="test" :unavailable="why('runtimes.test')" @press="form = 'runtimes.test'">Test a plugin…</KeyButton>
        <KeyButton act="run" :unavailable="calls.busy('runtimes.doctor')" @press="doctor">Doctor</KeyButton>
        <KeyButton act="reset" look="main" :unavailable="whyChange('runtimes.reset')" @press="would = { operation: 'runtimes.reset', name: page.name }">Reset…</KeyButton>
        <KeyButton act="remove" look="danger" :unavailable="page.is_default ? 'It is the default: it can only be reset' : whyChange('runtimes.remove')" @press="would = { operation: 'runtimes.remove', name: page.name }">Remove…</KeyButton>
      </div>
      <p v-if="page.is_default" class="muted small">It is the default runtime, which is reset, never removed: calls install into it unless they need another one.</p>
      <p v-if="note" class="runtime-note" :class="NAMES[statusOf(page)]" role="status">{{ visible(note) }}</p>
    </template>
    <CallsCard :calls="calls" :told="toldOf" />
    <template v-if="page && !gone">
      <div class="runtimes-side">
        <div class="stack">
          <section class="card" aria-label="Installed packages">
            <div class="row"><h2>Installed packages</h2><span class="muted small">{{ page.installed.length ? `${many(page.installed.length, 'package')} by its uv.lock, for this system` : '' }}</span></div>
            <div v-if="page.installed.length" class="runtime-packages">
              <table aria-label="Installed packages">
                <thead><tr><th scope="col">Package</th><th scope="col">Version</th><th scope="col">Pinned</th></tr></thead>
                <tbody>
                  <tr v-for="one in page.installed" :key="one.name">
                    <td class="mono">{{ visible(one.name) }}<span v-if="byHand.has(canonical(one.name))" class="muted small"> added by hand</span></td>
                    <td class="mono">{{ visible(one.version) }}</td>
                    <td v-if="loose.has(canonical(one.name))">not pinned <KeyButton v-if="pins.get(canonical(one.name))" alike small :unavailable="whyChange('runtimes.install')" @press="pin(pins.get(canonical(one.name))!)">Pin {{ visible(pins.get(canonical(one.name))!) }}</KeyButton></td>
                    <td v-else class="muted">by the lock</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="muted">{{ page.built ? 'Its uv.lock can’t be read.' : 'It is not built yet: its first use builds it, or Reset does.' }}</p>
            <WarningList :warnings="warnings" />
          </section>
          <section class="card" aria-label="Recent runs">
            <div class="row"><h2 class="grow">Recent runs</h2><RouterLink :to="withQuery(pageIn(level, 'runs'), { runtime: page.name })">All of them<span class="hidden"> in it</span></RouterLink></div>
            <div v-if="page.recent_runs.length" class="scroll">
              <table aria-label="Recent runs">
                <thead><tr><th scope="col">Operation</th><th scope="col">Status</th><th scope="col">Started</th></tr></thead>
                <tbody>
                  <tr v-for="run in page.recent_runs" :key="run.run_id">
                    <td><RouterLink class="mono" :to="pageIn(level, 'runs', run.run_id)">{{ visible(run.operation) }}</RouterLink></td>
                    <td><StatusPill :status="run.status" /></td>
                    <td><TimeOf :at="run.started" /></td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="muted">No run in it is in history.</p>
          </section>
        </div>
        <aside class="stack">
          <section class="card" aria-label="Definition">
            <div class="row"><h2 class="grow">Definition</h2><span class="mono muted small">runtime.toml</span></div>
            <pre v-if="page.definition !== null" class="runtime-definition" tabindex="0" role="region" aria-label="runtime.toml">{{ visible(page.definition) }}</pre>
            <p v-else class="muted">It can’t be read.</p>
            <p class="muted small">It is all there is to it: a reset deletes everything else and builds that again. Backups keep it.</p>
          </section>
          <section class="stack part" aria-label="What Doctor finds">
            <h2>Doctor</h2>
            <p v-if="!page.findings.length" class="muted">It finds nothing wrong with {{ visible(page.name) }}. The button Doctor also starts it, and looks at its versions.</p>
            <FindingCard v-for="(finding, at) in page.findings" :key="finding.code + at" :level="level" :doctor="page.name" :finding="finding" @run="fixIt" />
          </section>
        </aside>
      </div>
      <OperationBox v-if="form" :key="form" :level="level" :operation="form" :title="`${FORMS[form].title} ${page.name}`" :does="FORMS[form].does" :filled="{ name: page.name }" :shown="[...FORMS[form].shown]" :keeps="keeps" @started="started" @cancel="form = null">
        <p class="small">{{ FORMS[form].about }}</p>
      </OperationBox>
      <WouldBox v-if="would" :calls="calls" :would="would" :used="inUse" @done="would = null" />
      <CallBox v-if="fixing?.operation && fixing.values" :level="level" :operation="fixing.operation" :filled="fixing.values" :then="now" @done="fixing = null" />
    </template>
    <p v-else-if="!gone && !failure" class="muted">Asking for the runtime…</p>
  </section>
</template>
