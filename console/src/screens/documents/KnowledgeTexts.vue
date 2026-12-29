<script setup lang="ts">
// Under the documents whose title has what is typed: those whose text has it, each with the line that does,
// the best match first. The filters of the page hold for both, and a document stands in one of them.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import MarkedText from '../../components/MarkedText.vue'
import StagePill from '../../components/StagePill.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { MOST, useSortedList } from '../../list'
import { piecesOf } from '../../marks'
import { atWords, foundOf } from '../../sought'
import { visible } from '../../text'
import { openIn } from '../artifacts/address'
import { type FoundInTexts, titleOf } from './shapes'

const props = defineProps<{
  level: string
  /** The filters of the page, `title` what is typed. */
  filters: Record<string, string>
  /** The ids of those that stand above by their title; null until that is known. Asked and not handed over,
   * so that this is as old here as there: who walks the rows waits for one list or for the other. */
  above: () => readonly string[] | null
  /** Whether there are more of those: the key for more is theirs then. */
  isMoreAbove: boolean
}>()

const above = computed(() => props.above())
const { rows, more, failure, loading, loadingMore, full, loadMore } = useSortedList({
  question: () => {
    const { title: text, kind, without_kind, stage, level, status, tags } = props.filters
    return Object.fromEntries(Object.entries({ text, kind, without_kind, stage, level, status, tags }).filter(([, value]) => value)) as { text: string }
  },
  ask: async (of, limit, signal) => {
    const found = await get<FoundInTexts>(inLevel(props.level, 'documents', 'texts'), { ...of, limit }, signal)
    return { rows: found.documents.map((one) => ({ one, to: atWords(openIn(props.level, { ...one, type: 'document' }), { id: one.id, text: of.text, snippet: one.snippet }) })), more: found.more }
  },
  every: () => 30_000,
  own: 'failure',
  name: 'texts',
  isWaitedFor: () => above.value?.length === 0, // whoever walks the titles meets these later
})
const shown = computed(() => rows.value.filter(({ one }) => !above.value?.includes(one.id)))
</script>

<template>
  <section class="in-texts stack" aria-label="In their text">
    <p v-if="above && !above.length && (loading || failure || shown.length)" class="muted">No title has it.</p>
    <h2>In their text <span class="muted small" role="status">{{ loading && !failure ? 'Looking in the texts…' : shown.length ? `${shown.length}${more ? '+' : ''}, the best match first` : '' }}</span></h2>
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="!loading && !failure && !shown.length && above">
      <p v-if="above.length" class="muted">No other document has it in its text, where a word is found from its start on.</p>
      <EmptyState v-else title="No title and no text has that, with these filters">
        <span>In a text a word is found from its start on, in a title any part of it. Try fewer words or the start of one, clear the filters, or look at other statuses: archived ones are left out until then.</span>
      </EmptyState>
    </template>
    <article v-for="{ one, to } in shown" :key="one.id" :data-row="one.id" class="card result">
      <div class="row tight">
        <RouterLink class="result-name" :to="to" :data-found="foundOf(to)">{{ visible(titleOf(one)) }}</RouterLink>
        <span class="pill is-quiet">{{ visible(one.kind) }}</span>
        <StagePill v-if="one.stage" :stage="one.stage" />
        <StatusPill v-if="one.status !== 'active'" :status="one.status" />
        <span class="result-where muted small"><LevelDot :personal="one.level === 'personal'" /><TimeOf :at="one.updated" /></span>
      </div>
      <div class="snippet"><MarkedText :pieces="piecesOf(one.snippet)" /></div>
    </article>
    <div v-if="more && shown.length" class="row">
      <KeyButton v-if="!full" v-bind="isMoreAbove ? { alike: true as const } : { act: 'showMore' as const }" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More found in texts</KeyButton>
      <span v-else class="muted">The list stops at {{ MOST }}: another word finds the others.</span>
    </div>
  </section>
</template>
