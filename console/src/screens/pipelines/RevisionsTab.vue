<script setup lang="ts">
// Every revision of a pipeline, and what changed between any two, step by step.
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, failureOf, get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn, withQuery } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { many, number } from '../lakes/words'
import type { Change, Diff, Pipeline } from './shapes'

const props = defineProps<{ level: string; name: string; pipeline: Pipeline }>()
const from = defineModel<string>('from', { required: true })
const to = defineModel<string>('to', { required: true })
const emit = defineEmits<{ compare: [from: string, to: string] }>()

const FIRST = 20
const all = ref(false)
const revisions = computed(() => props.pipeline.revisions)
const listed = computed(() => (all.value ? revisions.value : revisions.value.slice(0, FIRST)))
const before = (rev: number) => revisions.value.find((one) => one.rev < rev)?.rev
/** What changed last, until the reader picks two; an address may hold any text. */
const pair = computed(() => {
  const known = (which: string) => revisions.value.some(({ rev }) => String(rev) === which)
  const second = known(to.value) ? Number(to.value) : revisions.value[0]?.rev ?? 0
  return { from: known(from.value) ? Number(from.value) : before(second) ?? second, to: second }
})
const same = computed(() => pair.value.from === pair.value.to)

const came = shallowRef<Diff | null>(null)
/** What changed between the two that are picked: not between those that were before, while it is on its way. */
const diff = computed(() => (came.value?.a === pair.value.from && came.value.b === pair.value.to ? came.value : null))
const failure = shallowRef<Failure | null>(null)
let asked: AbortController | undefined
watch(() => [pair.value.from, pair.value.to], async () => {
  asked?.abort()
  const mine = (asked = new AbortController())
  failure.value = null
  if (same.value) return
  try {
    const said = await get<Diff>(inLevel(props.level, 'pipelines', 'pipeline', props.name, 'diff'), { a: pair.value.from, b: pair.value.to }, mine.signal)
    if (!mine.signal.aborted) came.value = said
  } catch (error) {
    if (!mine.signal.aborted) failure.value = failureOf(error)
  }
}, { immediate: true })
onBeforeUnmount(() => asked?.abort())

/** What was changed: a step that is new or gone is said so, and any other thing by its place. */
const whatOf = ({ what, before: was, after }: Change) =>
  (what === 'step' && was === null ? 'a new step' : what === 'step' && after === null ? 'the step was removed' : visible(what))
</script>

<template>
  <div class="cards">
    <section class="stack" aria-label="Revisions">
      <table>
        <thead><tr><th scope="col">Revision</th><th scope="col">Saved</th><th scope="col" class="amount">Steps</th></tr></thead>
        <tbody>
          <tr v-for="one in listed" :key="one.rev">
            <td><KeyButton alike look="head" :label="`What rev ${one.rev} changed`" @press="emit('compare', String(before(one.rev) ?? one.rev), String(one.rev))">rev {{ one.rev }}</KeyButton></td>
            <td><span :title="wholeMoment(one.saved_at)">{{ startedAt(one.saved_at) }}</span><div v-if="one.problem" class="says-failed small">can’t be run by this toft</div></td>
            <td class="amount"><RouterLink :to="withQuery(pageIn(level, 'pipelines', name), { rev: one.rev })" :aria-label="`Draw rev ${one.rev}`">{{ one.steps === null ? 'draw' : number(one.steps) }}</RouterLink></td>
          </tr>
        </tbody>
      </table>
      <div v-if="listed.length < revisions.length" class="row"><KeyButton keys="Alt+L" @press="all = true">{{ many(revisions.length - listed.length, 'older revision') }}</KeyButton></div>
      <p v-else-if="pipeline.count > revisions.length" class="muted small">These are the last {{ number(revisions.length) }} of {{ number(pipeline.count) }}.</p>
      <p class="muted small">Pick a revision to see what it changed, or its number of steps to draw them.</p>
    </section>
    <section class="card double" aria-label="What changed">
      <div class="row">
        <h2 class="grow">What changed</h2>
        <label class="labelled">From
          <select aria-label="From" :value="String(pair.from)" @change="from = ($event.target as HTMLSelectElement).value">
            <option v-for="{ rev } in revisions" :key="rev" :value="String(rev)">rev {{ rev }}</option>
          </select>
        </label>
        <label class="labelled">to
          <select aria-label="To" :value="String(pair.to)" @change="to = ($event.target as HTMLSelectElement).value">
            <option v-for="{ rev } in revisions" :key="rev" :value="String(rev)">rev {{ rev }}</option>
          </select>
        </label>
      </div>
      <p v-if="same" class="muted" role="status">{{ revisions.length === 1 ? 'Only one revision so far.' : 'Pick two different revisions to compare them.' }}</p>
      <ErrorBox v-else-if="failure" :issue="failure" />
      <template v-else-if="diff">
        <p class="muted" role="status">{{ diff.changes.length ? many(diff.changes.length, 'change') : 'Nothing changed between them.' }}</p>
        <div v-for="(one, at) in diff.changes" :key="at" class="change">
          <div class="change-what"><b v-if="one.step" class="mono">{{ visible(one.step) }}</b> {{ whatOf(one) }}</div>
          <div v-if="one.before !== null" class="change-side is-removed"><span aria-hidden="true">−</span><span class="hidden">before</span><span>{{ visible(one.before) }}</span></div>
          <div v-if="one.after !== null" class="change-side is-added"><span aria-hidden="true">+</span><span class="hidden">after</span><span>{{ visible(one.after) }}</span></div>
        </div>
      </template>
      <p v-else class="muted" role="status">Comparing them…</p>
      <p class="muted small">Steps are matched by their ids. Saving an earlier document again takes a change back.</p>
    </section>
  </div>
</template>
