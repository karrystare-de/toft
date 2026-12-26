<script setup lang="ts">
// Screen 27: a level's runtimes with what the doctor finds wrong with each, and its package store.
// What they take is counted beside the page, as reading a runtime's folders takes long.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useFilters } from '../../filters'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { humanSize } from '../../size'
import { inWords, visible } from '../../text'
import { wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { useCalls } from '../calls/calls'
import CallsCard from '../calls/CallsCard.vue'
import OperationBox from '../calls/OperationBox.vue'
import { many, number } from '../lakes/words'
import CallBox from '../search/CallBox.vue'
import { useLeft } from '../search/left'
import FindingCard from '../storage/FindingCard.vue'
import type { Fix } from '../storage/shapes'
import type { Line, Listed, Sizes } from './shapes'
import { expiresOf, isStale, LOOKS, madeOf, sizeOf, statusOf, toldOf, usedOf } from './words'
import { type Would, wouldOf } from './would'
import WouldBox from './WouldBox.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Listed | null>(null)
useKept('runtimes', found)
const { failure, now } = usePoll<Listed>({
  ask: (signal) => get(inLevel(props.level, 'runtimes'), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => 15_000,
  whenShown: true,
})
const sizes = shallowRef<Sizes | null>(null)
useKept('sizes', sizes)
const { now: count } = usePoll<Sizes>({
  ask: (signal) => get(inLevel(props.level, 'runtimes', 'sizes'), {}, signal),
  got: (answer) => { sizes.value = answer },
  every: () => (sizes.value?.left ? 1500 : 60_000),
  key: () => found.value?.runtimes.length,
})
const calls = useCalls({ level: props.level, module: 'runtimes', name: '' }, () => {
  void now()
  void count()
})

const lines = computed(() => found.value?.runtimes ?? [])
const left = computed(() => sizes.value?.left ?? 1)
const sizeOfLine = (line: Line) => sizeOf(sizes.value?.runtimes[line.scope], left.value)
const says = computed(() => {
  const all = Object.values(sizes.value?.runtimes ?? {}).reduce((sum, { bytes }) => sum + (bytes ?? 0), 0)
  return [many(lines.value.length, 'runtime') + ` in ${name.value}`, sizes.value && lines.value.length && `${humanSize(all)}${left.value ? ' so far' : ''}`,
    sizes.value?.store && 'plus the package store'].filter(Boolean).join(' · ')
})

const { filters, filtered, pick, clear } = useFilters(['status', 'made'])
const isOf = (line: Line, status: string) => (status === 'stale' ? isStale(line) : statusOf(line) === status)
const choices = computed(() => {
  const known = [...new Set([...lines.value.map(statusOf), ...(lines.value.some(isStale) ? ['stale'] : []), ...(filters.value.status ? [filters.value.status] : [])])]
  return known.map((status) => ({ status, count: lines.value.filter((line) => isOf(line, status)).length }))
})
const made = computed(() => [...new Set([...lines.value.map((line) => String(line.made_by)), ...(filters.value.made ? [filters.value.made] : [])])])
const MADE: Record<string, string> = { manual: 'by hand', auto: 'by toft', pipeline: 'for a pipeline' }
const rows = computed(() => lines.value.filter((line) => (!filters.value.status || isOf(line, filters.value.status)) && (!filters.value.made || line.made_by === filters.value.made)))

const FIRST = 10
const shown = ref(FIRST)
const findings = computed(() => lines.value.flatMap((line) => line.findings.map((finding, at) => ({ finding, runtime: line.name, key: `${line.name} ${finding.code} ${at}` }))))

const store = computed(() => sizes.value?.store ?? null)
const most = computed(() => found.value?.store_large_at ?? 0)
const isLarge = computed(() => (store.value?.bytes ?? 0) > most.value)

/** A form that is open: its operation, and what it says over its fields. */
const FORMS = {
  'runtimes.create': { title: 'New runtime', does: 'Create', says: 'New runtime', shown: ['features', 'expires_after'], keys: 'new' },
  'runtimes.download': { title: 'Fill the package store ahead of time', does: 'Download', says: 'Download ahead', shown: ['features', 'package'], keys: 'download' },
} as const
const form = ref<keyof typeof FORMS | null>(null)
const keeps = computed(() => useLeft(props.level, ['runtimes', form.value ? FORMS[form.value].keys : '']))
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
const closed = computed(() => notActive(props.level))
const doctor = () => void calls.begin('runtimes.doctor', {}, 'Doctor')
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Runtimes</h1>
        <div class="muted">{{ found ? says : `The runtimes of ${name}.` }}</div>
      </div>
      <template v-if="found">
        <KeyButton act="run" :unavailable="calls.busy('runtimes.doctor')" @press="doctor">Doctor</KeyButton>
        <KeyButton act="downloadAhead" :unavailable="closed ?? calls.busy('runtimes.download')" @press="form = 'runtimes.download'">Download ahead…</KeyButton>
        <KeyButton act="add" look="main" :unavailable="closed ?? calls.busy('runtimes.create')" @press="form = 'runtimes.create'">New runtime</KeyButton>
      </template>
    </div>
    <CallsCard :calls="calls" :told="toldOf" />
    <EmptyState v-if="found && !lines.length" :title="`No runtimes in ${name} yet`">
      <span>You seldom make one yourself: the first call that needs a driver makes the default runtime, and installs what it needs into it. New runtime makes one by hand.</span>
    </EmptyState>
    <div v-if="found && (lines.length || store)" class="runtimes-side">
      <div class="stack">
        <template v-if="lines.length">
          <div class="row">
            <div class="row tight" role="group" aria-label="Status">
              <span class="choices-name bare">Status</span>
              <KeyButton alike look="chip" :current="!filters.status" @press="pick({ status: '' })">All<span class="count">{{ number(lines.length) }}</span></KeyButton>
              <KeyButton v-for="{ status, count: many_ } in choices" :key="status" alike look="chip" :current="filters.status === status" @press="pick({ status })">{{ inWords(status) }}<span class="count">{{ number(many_) }}</span></KeyButton>
            </div>
            <div class="row tight" role="group" aria-label="Made">
              <span class="choices-name bare">Made</span>
              <KeyButton alike look="chip" :current="!filters.made" @press="pick({ made: '' })">Any way</KeyButton>
              <KeyButton v-for="by in made" :key="by" alike look="chip" :current="filters.made === by" @press="pick({ made: by })">{{ MADE[by] ?? inWords(by) }}</KeyButton>
            </div>
            <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear filters</KeyButton>
          </div>
          <div v-if="rows.length" class="scroll">
            <table class="runtimes-list" aria-label="Runtimes">
              <thead><tr><th v-for="head in ['Runtime', 'Features', 'Status', 'Size', 'Last used', 'Expires']" :key="head" scope="col">{{ head }}</th></tr></thead>
              <tbody>
                <tr v-for="line in rows" :key="line.scope" :data-row="line.scope">
                  <td><RouterLink class="mono strong" :to="pageIn(level, 'runtimes', line.name)">{{ visible(line.name) }}</RouterLink><div class="muted small">{{ visible(madeOf(line)) }}</div></td>
                  <td>
                    <span class="runtime-features"><span v-for="feature in line.features" :key="feature" class="mono">{{ visible(feature) }}</span><span v-if="line.packages.length" class="muted small">{{ many(line.packages.length, 'package') }} by hand</span><span v-if="!line.features.length && !line.packages.length" class="muted">none</span></span>
                  </td>
                  <td><span class="runtime-status"><span class="pill" :class="LOOKS[statusOf(line)]">{{ inWords(statusOf(line)) }}</span><span v-if="isStale(line)" class="pill is-partial">stale</span></span></td>
                  <td>{{ sizeOfLine(line) }}</td>
                  <td :title="wholeMoment(line.last_used_at)">{{ usedOf(line) }}</td>
                  <td :title="line.expires_at ? wholeMoment(line.expires_at) : undefined">{{ expiresOf(line) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <EmptyState v-else title="No runtimes match these filters"><span>Clear them to see all {{ number(lines.length) }}.</span></EmptyState>
        </template>
        <section class="stack part" aria-label="What Doctor finds">
          <h2>What Doctor finds <span v-if="findings.length" class="count">{{ number(findings.length) }}</span></h2>
          <p v-if="!findings.length" class="muted">Nothing: each runtime is built, fits toft’s checkout, and has its packages pinned.</p>
          <FindingCard v-for="{ finding, runtime, key } in findings.slice(0, shown)" :key="key" :level="level" :doctor="runtime" :finding="finding" @run="fixIt" />
          <div v-if="findings.length > shown" class="row"><KeyButton act="showMore" @press="shown += 50">More findings</KeyButton><span class="muted small">{{ number(shown) }} of {{ number(findings.length) }} shown</span></div>
        </section>
      </div>
      <aside class="stack">
        <section class="card" aria-label="Package store">
          <div class="row"><h2 class="grow">Package store</h2><span class="mono muted small">{{ visible(store?.scope ?? 'runtimes/store') }}</span></div>
          <template v-if="store">
            <p><b>{{ sizeOf(store, left) }}</b><span v-if="store.bytes === null && store.size_problem" class="muted"> {{ visible(store.size_problem) }}</span></p>
            <meter v-if="store.bytes !== null && most" class="store-bar" :class="{ 'is-large': isLarge }" :value="Math.min(store.bytes, most)" :max="most" :aria-label="`${humanSize(store.bytes)} of the ${humanSize(most)} that Doctor finds large`" />
            <p v-if="store.bytes !== null" class="small">{{ isLarge ? `Past ${humanSize(most)}, so Doctor says STORE_LARGE. A clean-up removes the wheels no runtime uses.` : `Under the ${humanSize(most)} that Doctor finds large.` }}</p>
          </template>
          <p v-else class="muted">{{ sizes ? 'There is none yet: the first runtime makes it.' : 'Asking…' }}</p>
          <p class="muted small">Every runtime of {{ name }} installs from this store, also offline. Projects never do: they install from the index.</p>
        </section>
        <section class="card" aria-label="Clean up">
          <h2>Clean up</h2>
          <p class="small">Removes runtimes that expired or that toft made and no call used for a month, those of pipelines that are gone, and wheels no runtime uses. It says first what it would remove.</p>
          <div class="row"><KeyButton act="dryRun" :unavailable="closed ?? calls.busy('runtimes.gc')" @press="would = { operation: 'runtimes.gc' }">What would go…</KeyButton></div>
        </section>
      </aside>
    </div>
    <p v-else-if="!found && !failure" class="muted">Asking for the runtimes of {{ name }}…</p>
    <OperationBox v-if="form" :key="form" :level="level" :operation="form" :title="FORMS[form].title" :does="FORMS[form].does" :filled="{}" :shown="[...FORMS[form].shown]" :keeps="keeps" @started="started" @cancel="form = null">
      <p v-if="form === 'runtimes.create'" class="small">You seldom need one: a call installs what it needs into default, or makes a runtime of its own when that can’t go with what default has.</p>
      <p v-else class="small">For example before you go offline: what these features need is fetched into the store, and no runtime changes.</p>
    </OperationBox>
    <WouldBox v-if="would" :calls="calls" :would="would" @done="would = null" />
    <CallBox v-if="fixing?.operation && fixing.values" :level="level" :operation="fixing.operation" :filled="fixing.values" :then="now" @done="fixing = null" />
  </section>
</template>
