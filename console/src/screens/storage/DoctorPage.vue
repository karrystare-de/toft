<script setup lang="ts">
// Screen 33, Doctor: what every doctor of toft found in a level the last time it looked. It looks
// when the reader asks, and again when a fix that was run from here has ended.
import { computed, ref, shallowRef, watch } from 'vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import CallBox from '../search/CallBox.vue'
import { findingsOf, goesOn, howMany, moduleOf, notesOf, useLook } from './doctor'
import FindingCard from './FindingCard.vue'
import { useScopes } from './scopes'
import type { Doctor, Fix } from './shapes'
import StorageHead from './StorageHead.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const storage = useScopes(props.level)
const doctor = useLook(props.level)
const { look, known, going, busy, found, run } = doctor

const { filters, one } = useFilters(['of'] as const)
const of = one('of')
const doctors = computed(() => look.value?.doctors ?? [])
const picked = computed(() => doctors.value.filter((each) => !filters.value.of || moduleOf(each) === filters.value.of))
const choices = computed(() => [
  { value: '', label: 'All', count: found.value ?? 0 },
  ...doctors.value.filter((each) => howMany(each) || moduleOf(each) === filters.value.of)
    .map((each) => ({ value: moduleOf(each), label: moduleOf(each), count: howMany(each) })),
])
function says(each: Doctor): { text: string; look: string } {
  const n = howMany(each)
  if (each.state === 'waiting') return { text: 'waiting', look: 'is-quiet' }
  if (each.state === 'running') return { text: each.seconds ? `running for ${each.seconds} s` : 'running', look: 'is-running' }
  if (each.state === 'ok') return { text: 'clean', look: 'is-success' }
  if (each.state === 'found') return { text: `${n} finding${n === 1 ? '' : 's'}`, look: 'is-partial' }
  return { text: each.state, look: 'is-failed' }
}
const slow = computed(() => !!look.value && !look.value.going && doctors.value.some(goesOn))

const fixing = shallowRef<Fix | null>(null)
const FIRST = 20
const shown = ref(FIRST)
watch(() => [filters.value.of, look.value?.at], () => { shown.value = FIRST })
const findings = computed(() => picked.value.flatMap((each) => findingsOf(each).map((finding, at) => ({ finding, doctor: each.operation, key: `${each.operation} ${at}` }))))
const left = computed(() => picked.value.reduce((sum, { more }) => sum + more, 0))
</script>

<template>
  <section class="page">
    <StorageHead :level="level" :storage="storage" :doctor="doctor">
      <KeyButton keys="Alt+R" look="main" :unavailable="busy" @press="run">{{ look ? 'Run Doctor again' : 'Run Doctor' }}</KeyButton>
    </StorageHead>
    <CallBox v-if="fixing?.operation && fixing.values" :level="level" :operation="fixing.operation" :filled="fixing.values" :then="run" @done="fixing = null" />
    <template v-if="look">
      <p role="status">
        <template v-if="look.going">Doctor is looking at {{ name }}: what it finds shows as each doctor ends.</template>
        <template v-else>
          Doctor looked <span :title="wholeMoment(look.at)">{{ ago(look.at) }}</span> and found {{ found || 'nothing' }}{{ found ? ', each with how to fix it' : '' }}.
          <template v-if="slow">What still runs shows when it ends.</template>
        </template>
        <span class="muted"> <TypedCommand :command="`--tenant ${level} doctor`" /> finds the same.</span>
      </p>
      <section class="card" aria-label="Doctors">
        <ul class="doctors">
          <li v-for="each in doctors" :key="each.operation"><span class="mono">{{ moduleOf(each) }}</span> <span class="pill" :class="says(each).look">{{ says(each).text }}</span></li>
        </ul>
      </section>
      <ChoiceRow v-if="choices.length > 1" v-model="of" name="Doctor" keys="Alt+F" :choices="choices" chips />
      <FindingCard v-for="{ finding, doctor: its, key } in findings.slice(0, shown)" :key="key" :level="level" :doctor="its" :finding="finding" @run="fixing = $event" />
      <div v-if="findings.length > shown" class="row"><KeyButton keys="Alt+M" @press="shown += 100">More findings</KeyButton><span class="muted small">{{ shown }} of {{ findings.length }} shown</span></div>
      <p v-if="left && findings.length <= shown" class="muted">{{ left }} more: <TypedCommand :command="`--tenant ${level} doctor`" /> lists them all.</p>
      <template v-for="each in picked" :key="each.operation">
        <p v-for="(note, at) in notesOf(each)" :key="at" class="note"><span class="mono">{{ moduleOf(each) }}</span> {{ visible(note.message) }}<template v-if="note.hint"> {{ visible(note.hint) }}</template></p>
      </template>
      <EmptyState v-if="!findings.length && !going" :title="`Doctor found nothing in ${name}`"><span>Run it again after a change.</span></EmptyState>
    </template>
    <EmptyState v-else-if="known" :title="`Doctor has not looked at ${name} yet`">
      <span>It looks at {{ name }}’s storage, runtimes, artifacts and the rest, changes nothing of yours, and gives a command for each thing it finds. Press Run Doctor.</span>
    </EmptyState>
    <p v-else class="muted">Asking what Doctor found…</p>
  </section>
</template>
