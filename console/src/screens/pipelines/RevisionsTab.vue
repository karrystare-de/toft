<script setup lang="ts">
// Every revision of a pipeline, and what changed between any two, step by step. The server reads
// each one whole to list it, so they are asked for here alone, and again only when one was saved.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import { followLost } from '../../focus'
import { pageIn, withQuery } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useKept } from '../../visits'
import { many, number } from '../lakes/words'
import type { Change, Diff, Revisions } from './shapes'

const props = defineProps<{ level: string; name: string; count: number; latest: number }>()
const from = defineModel<string>('from', { required: true })
const to = defineModel<string>('to', { required: true })
const emit = defineEmits<{ compare: [from: string, to: string] }>()

const [FIRST, MOST] = [20, 200]
const asking = (what: string) => inLevel(props.level, 'pipelines', 'pipeline', props.name, what)
const came = shallowRef<Revisions & { limit: number } | null>(null)
useKept('revisions', came)
const limit = ref(came.value?.limit ?? FIRST)
const revisions = computed(() => came.value?.revisions ?? [])
const isAll = computed(() => !!came.value && (came.value.limit === MOST || revisions.value.length >= came.value.count))
const known = (which: string) => revisions.value.some(({ rev }) => String(rev) === which)
/** The address names one that may be among the older ones; it may hold any text. */
const seeks = computed(() => !isAll.value && [from.value, to.value].some((which) => /^\d+$/.test(which) && !known(which)))
usePoll<Revisions & { limit: number }>({
  ask: async (signal) => {
    const most = limit.value
    return { ...await get<Revisions>(asking('revisions'), { limit: most + 1 }, signal), limit: most } // and the one that the last of them changed
  },
  got: (said) => {
    came.value = said
    if (seeks.value) limit.value = MOST
  },
  every: () => null,
  key: () => `${limit.value} ${props.count} ${props.latest}`,
})
const listed = computed(() => revisions.value.filter(({ rev }, place) => place < (came.value?.limit ?? 0) || rev === props.latest))
const older = computed(() => Math.min(MOST, came.value?.count ?? 0) - listed.value.length)
// the key that asked for the older ones is gone with them there: the first of them has the focus then
const table = useTemplateRef('table')
followLost(() => older.value > 0, () => table.value?.querySelectorAll<HTMLElement>('tbody button')[FIRST])
const before = (rev: number) => revisions.value.find((one) => one.rev < rev)?.rev
/** What changed last, until the reader picks two. */
const pair = computed(() => {
  const second = known(to.value) ? Number(to.value) : revisions.value[0]?.rev ?? 0
  return { from: known(from.value) ? Number(from.value) : before(second) ?? second, to: second }
})
const same = computed(() => pair.value.from === pair.value.to)

const compared = shallowRef<Diff | null>(null)
/** What changed between the two that are picked: not between those that were before, while it is on its way. */
const diff = computed(() => (compared.value?.a === pair.value.from && compared.value.b === pair.value.to ? compared.value : null))
const { failure } = usePoll<Diff | null>({
  ask: async (signal) => (same.value || seeks.value ? null : get<Diff>(asking('diff'), { a: pair.value.from, b: pair.value.to }, signal)),
  got: (said) => { compared.value = said },
  every: () => null,
  key: () => (seeks.value ? '' : `${pair.value.from} ${pair.value.to}`),
  own: 'failure',
})

/** What was changed: a step that is new or gone is said so, and any other thing by its place. */
const whatOf = ({ what, before: was, after }: Change) =>
  (what === 'step' && was === null ? 'a new step' : what === 'step' && after === null ? 'the step was removed' : visible(what))
</script>

<template>
  <div class="cards">
    <section class="stack" aria-label="Revisions">
      <p v-if="!came" class="muted">Asking for its revisions…</p>
      <table v-else ref="table" aria-label="Every revision">
        <thead><tr><th scope="col">Revision</th><th scope="col">Saved</th><th scope="col" class="amount">Steps</th></tr></thead>
        <tbody>
          <tr v-for="one in listed" :key="one.rev">
            <td><KeyButton alike look="head" :label="`What rev ${one.rev} changed`" @press="emit('compare', String(before(one.rev) ?? one.rev), String(one.rev))">rev {{ one.rev }}</KeyButton></td>
            <td><TimeOf :at="one.saved_at" /><div v-if="one.problem" class="went-failed small">can’t be run by this toft</div></td>
            <td class="amount"><RouterLink :to="withQuery(pageIn(level, 'pipelines', name), { rev: one.rev })" :aria-label="`Draw rev ${one.rev}`">{{ one.steps === null ? 'draw' : number(one.steps) }}</RouterLink></td>
          </tr>
        </tbody>
      </table>
      <div v-if="older > 0" class="row"><KeyButton act="showMore" :unavailable="limit === MOST ? 'They are on their way' : null" @press="limit = MOST">{{ many(older, 'older revision') }}</KeyButton></div>
      <p v-else-if="came && came.count > listed.length" class="muted small">These are the last {{ number(listed.length) }} of {{ number(came.count) }}.</p>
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
      <p v-if="!came || seeks" class="muted" role="status">Asking for the two…</p>
      <p v-else-if="same" class="muted" role="status">{{ revisions.length === 1 ? 'Only one revision so far.' : 'Pick two different revisions to compare them.' }}</p>
      <ErrorBox v-else-if="failure" :issue="failure" />
      <template v-else-if="diff">
        <p class="muted" role="status">{{ diff.changes.length ? many(diff.changes.length, 'change') : 'Nothing changed between them.' }}</p>
        <div v-for="(one, at) in diff.changes" :key="at" class="rev-change">
          <div class="rev-change-what"><b v-if="one.step" class="mono">{{ visible(one.step) }}</b> <span v-if="one.was" class="muted">({{ visible(one.was) }} before)</span> {{ whatOf(one) }}</div>
          <div v-if="one.before !== null" class="rev-change-side is-removed"><span aria-hidden="true">−</span><span class="hidden">before: </span><span>{{ visible(one.before) }}</span></div>
          <div v-if="one.after !== null" class="rev-change-side is-added"><span aria-hidden="true">+</span><span class="hidden">after: </span><span>{{ visible(one.after) }}</span></div>
        </div>
      </template>
      <p v-else class="muted" role="status">Comparing them…</p>
      <p class="muted small">A step with a name is matched by it, and any other by what it does. Saving an earlier document again takes a change back.</p>
    </section>
  </div>
</template>
