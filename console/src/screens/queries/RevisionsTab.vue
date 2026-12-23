<script setup lang="ts">
// Every text a query has had, and what changed between any two, the edited one too.
import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post } from '../../api'
import DiffTable from '../../components/DiffTable.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import WarningList from '../../components/WarningList.vue'
import { changeSaid } from '../../diff'
import { pageIn, withQuery } from '../../levels'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import type { Diff, Query } from './shapes'

const props = defineProps<{
  level: string
  query: Query
  /** The edited text; undefined when there is none. */
  edited?: string
}>()
/** What the edited text is among the revisions. */
const EDITED = 'edited'
const from = defineModel<string>('from', { required: true })
const to = defineModel<string>('to', { required: true })
const revisions = computed(() => props.query.revisions)
/** What changed last, or in the edit, until the reader picks two. An edit that is gone, and what an
 * address holds that is no revision, is as if none was picked. */
const pair = computed(() => {
  const [last, one] = revisions.value
  const known = (which: string) => (which === EDITED ? props.edited !== undefined : revisions.value.some(({ rev }) => String(rev) === which))
  const second = known(to.value) ? to.value : props.edited !== undefined ? EDITED : String(last?.rev ?? '')
  const first = from.value !== EDITED && known(from.value) ? from.value : String((second === EDITED ? props.query.latest : revisions.value.find(({ rev }) => rev < Number(second))?.rev ?? one?.rev) ?? '')
  return { from: first, to: second }
})
const same = computed(() => pair.value.from === pair.value.to || !pair.value.from)

const diff = shallowRef<Diff | null>(null)
const failure = shallowRef<Failure | null>(null)
let asked: AbortController | undefined
watch(() => [pair.value.from, pair.value.to, pair.value.to === EDITED ? props.edited : null], async () => {
  asked?.abort()
  const mine = (asked = new AbortController())
  const { from: a, to: b } = pair.value
  failure.value = null
  if (same.value) {
    diff.value = null
    return
  }
  try {
    const at = (what: string) => inLevel(props.level, 'query', props.query.name, what)
    const said = b === EDITED
      ? await post<Diff>(at('compare'), { rev: a, sql: props.edited })
      : await get<Diff>(at('diff'), { a, b }, mine.signal)
    if (!mine.signal.aborted) diff.value = said
  } catch (error) {
    if (!mine.signal.aborted) [failure.value, diff.value] = [failureOf(error), null]
  }
}, { immediate: true })

onBeforeUnmount(() => asked?.abort())

const endingsOnly = computed(() => !!diff.value?.warnings?.some(({ code }) => code === 'LINE_ENDINGS_ONLY'))
const said = (which: string) => (which === EDITED ? 'the edited text' : `rev ${which}`)
</script>

<template>
  <div class="cards">
    <section class="card" aria-label="Revisions">
      <h2>Revisions</h2>
      <ol class="revisions">
        <li v-if="edited !== undefined"><b>The edited text, not saved</b></li>
        <li v-for="revision in revisions" :key="revision.rev">
          <span class="row tight">
            <RouterLink class="mono strong" :to="withQuery(pageIn(level, 'queries', query.name), revision.rev === query.latest && edited === undefined ? {} : { rev: revision.rev })">rev {{ revision.rev }}</RouterLink>
            <span v-if="revision.rev === query.latest" class="pill is-quiet">latest</span>
            <span class="muted small" :title="wholeMoment(revision.saved_at)">{{ startedAt(revision.saved_at) }}</span>
          </span>
          <span class="muted small">{{ changeSaid(revision.added, revision.removed) || (revision.rev === 1 ? 'the first text' : '') }}</span>
          <code v-if="revision.changed" class="clamped">{{ revision.added ? '+' : '−' }} {{ visible(revision.changed) }}</code>
        </li>
      </ol>
      <p v-if="query.count > revisions.length" class="muted small">These are the last {{ revisions.length }} of {{ query.count }}.</p>
    </section>
    <section class="card double" aria-label="What changed">
      <div class="row">
        <label class="labelled">From
          <select aria-label="From" :value="pair.from" @change="from = ($event.target as HTMLSelectElement).value">
            <option v-for="{ rev } in revisions" :key="rev" :value="String(rev)">rev {{ rev }}</option>
          </select>
        </label>
        <label class="labelled">to
          <select aria-label="To" :value="pair.to" @change="to = ($event.target as HTMLSelectElement).value">
            <option v-if="edited !== undefined" :value="EDITED">the edited text</option>
            <option v-for="{ rev } in revisions" :key="rev" :value="String(rev)">rev {{ rev }}</option>
          </select>
        </label>
        <span class="grow" aria-live="polite">
          <template v-if="diff && !same">{{ changeSaid(diff.added, diff.removed) || 'The same text.' }}</template>
          <template v-else-if="same">{{ revisions.length === 1 && edited === undefined ? 'Only one revision so far.' : 'The same text.' }}</template>
        </span>
      </div>
      <ErrorBox v-if="failure" :issue="failure" />
      <template v-else-if="diff && !same">
        <WarningList v-if="diff.warnings?.length" :warnings="diff.warnings" />
        <p v-if="diff.coarse && !diff.warnings?.length" class="muted small">The texts have too many equal lines to compare every pair: some that did not change show as changed.</p>
        <DiffTable v-if="diff.diff" :diff="diff.diff" :endings="endingsOnly" :label="`What changed from ${said(pair.from)} to ${said(pair.to)}`" />
      </template>
    </section>
  </div>
</template>
