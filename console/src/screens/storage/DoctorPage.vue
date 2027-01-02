<script setup lang="ts">
// Screen 33, Doctor: what every doctor of toft found in a level the last time it looked. It looks
// when the reader asks, and again when a fix that was run from here has ended.
import { computed, nextTick, ref, shallowReactive, shallowRef, useTemplateRef, watch } from 'vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { focusIfLost } from '../../focus'
import { labelOf } from '../../levels'
import { visible } from '../../text'
import CallBox from '../search/CallBox.vue'
import { useLook } from './doctor'
import { findingsOf, goesOn, howMany, moduleOf, notesOf } from './look'
import FindingCard from './FindingCard.vue'
import FixLines from './FixLines.vue'
import { useScopes } from './scopes'
import type { Doctor, Finding, Fix } from './shapes'
import StorageHead from './StorageHead.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const storage = useScopes(props.level)
const doctor = useLook(props.level)
const { look, known, going, busy, found, run, again } = doctor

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

const FIRST = 20
const shown = ref(FIRST)
watch(() => [filters.value.of, look.value?.at], () => { shown.value = FIRST })
/** Each of them, with what it is known by in the next look too: what it says, and the which-th
 * that says it. */
function named(of: (doctor: Doctor) => Finding[]) {
  const met = new Map<string, number>()
  return picked.value.flatMap((each) => of(each).map((finding) => {
    const says = `${each.operation} ${finding.code} ${finding.message}`
    met.set(says, (met.get(says) ?? 0) + 1)
    return { finding, doctor: each, key: `${says} ${met.get(says)}` }
  }))
}
const findings = computed(() => named(findingsOf))
const notes = computed(() => named(notesOf))

/** How it goes with the fix of a card or a note that was run from here, until Doctor has looked again. */
const fixes = shallowReactive(new Map<string, string>())
const fixing = shallowRef<{ fix: Fix; key: string; then: () => Promise<void> } | null>(null)
function fixIt(fix: Fix, key: string): void {
  const then = async () => {
    fixes.set(key, 'its fix has ended: Doctor looks again')
    await again()
    fixes.delete(key)
  }
  fixing.value = { fix, key, then }
}

// a card or a note goes when it is mended, and may take the focus with it: the one in its place has it
const list = useTemplateRef('list')
const runButton = useTemplateRef('runButton')
const cards = () => [...list.value?.querySelectorAll<HTMLElement>('.finding, .page > .note') ?? []]
watch([findings, notes], async () => {
  const at = cards().findIndex((card) => card.contains(document.activeElement))
  if (at < 0) return
  await nextTick()
  const now = cards()
  focusIfLost(now[Math.min(at, now.length - 1)] ?? runButton.value)
})
const left = computed(() => picked.value.reduce((sum, { more }) => sum + more, 0))
</script>

<template>
  <section ref="list" class="page">
    <StorageHead :level="level" :storage="storage" :doctor="doctor">
      <KeyButton ref="runButton" act="run" look="main" :unavailable="busy" @press="run">{{ look ? 'Run Doctor again' : 'Run Doctor' }}</KeyButton>
    </StorageHead>
    <CallBox
      v-if="fixing?.fix.operation && fixing.fix.values" :level="level" :operation="fixing.fix.operation" :filled="fixing.fix.values" :then="fixing.then"
      @begun="fixes.set(fixing.key, 'its fix is running')" @done="fixing = null"
    />
    <template v-if="look">
      <span class="hidden" role="status">{{ look.going ? `Doctor is looking at ${name}.` : `Doctor found ${found || 'nothing'} in ${name}.` }}</span>
      <p>
        <template v-if="look.going">Doctor is looking at {{ name }}: what it finds shows as each doctor ends.{{ found ? ' What it found before shows until then.' : '' }}</template>
        <template v-else>
          Doctor looked <TimeOf :at="look.at" /> and found {{ found || 'nothing' }}{{ found ? ', each with how to fix it' : '' }}.
          <template v-if="slow">What still runs shows when it ends.</template>
        </template>
        <span class="muted"> <TypedCommand :command="`--tenant ${level} doctor`" /> finds the same.</span>
      </p>
      <section class="card" aria-label="Doctors">
        <ul class="doctors">
          <li v-for="each in doctors" :key="each.operation"><span class="mono">{{ moduleOf(each) }}</span> <span class="pill" :class="says(each).look">{{ says(each).text }}</span></li>
        </ul>
      </section>
      <ChoiceRow v-if="choices.length > 1" v-model="of" name="Doctor" act="kind" :choices="choices" chips />
      <FindingCard v-for="{ finding, doctor: its, key } in findings.slice(0, shown)" :key="key" :level="level" :doctor="its.operation" :finding="finding" :state="fixes.get(key)" @run="fixIt($event, key)" />
      <div v-if="findings.length > shown" class="row"><KeyButton act="showMore" @press="shown += 100">More findings</KeyButton><span class="muted small">{{ shown }} of {{ findings.length }} shown</span></div>
      <p v-if="left && findings.length <= shown" class="muted">{{ left }} more: <TypedCommand :command="`--tenant ${level} doctor`" /> lists them all.</p>
      <section v-for="{ finding: note, doctor: its, key } in notes" :key="key" class="note" tabindex="-1" :aria-label="`${note.code} of ${its.operation}`">
        <p><span class="mono">{{ moduleOf(its) }}</span> <SaidWords :text="note.message" /><template v-if="note.hint"> <SaidWords :text="note.hint" /></template> <span v-if="fixes.has(key)" class="pill is-running">{{ fixes.get(key) }}</span></p>
        <FixLines :level="level" :fixes="note.fixes" @run="fixIt($event, key)" />
      </section>
      <EmptyState v-if="!findings.length && !going" :title="`Doctor found nothing in ${name}`"><span>Run it again after a change.</span></EmptyState>
    </template>
    <EmptyState v-else-if="known" :title="`Doctor has not looked at ${name} yet`">
      <span>It looks at {{ name }}’s storage, runtimes, artifacts and the rest, changes nothing of yours, and gives a command for each thing it finds. Press Run Doctor.</span>
    </EmptyState>
    <p v-else class="muted">Asking what Doctor found…</p>
  </section>
</template>
