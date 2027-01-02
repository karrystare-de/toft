<script setup lang="ts">
// What the owner wrote in this tenant, to pick from, and what was promoted before. Reading it
// records no run.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useAsked } from '../../behind'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TimeOf from '../../components/TimeOf.vue'
import { choicesFrom } from '../../counts'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { pageIn, start } from '../../levels'
import { usePoll } from '../../poll'
import { many as counted, visible } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import type { Listed, Past } from './shapes'
import type { Promote } from './store'
import { isTitle, typeOf } from './words'
import { unsaved } from './work'

const props = defineProps<{ promote: Promote }>()
const emit = defineEmits<{ scan: [] }>()
const { level, work, running } = props.promote
const name = visible(level)

const { filters, filtered, clear, one, typing } = useFilters(['type'], ['text'])
const text = typing('text')
const type = one('type')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)

const question = () => ({ text: filters.value.text, type: filters.value.type })
const listed = shallowRef<{ of: string; answer: Listed } | null>(null)
useKept('listed', listed)
const { failure } = usePoll({
  ask: async (signal) => {
    const of = question()
    return { of: JSON.stringify(of), answer: await get<Listed>(inLevel(level, 'promote'), of, signal) }
  },
  got: (answer) => { listed.value = answer },
  every: () => 15_000,
  key: () => JSON.stringify(question()),
})
const loading = computed(() => listed.value?.of !== JSON.stringify(question()))
useAsked({ behind: () => loading.value, failure: () => failure.value })
const rows = computed(() => listed.value?.answer.things ?? [])
const counts = computed(() => listed.value?.answer.counts ?? [])
const matching = computed(() => counts.value
  .filter(({ type: of }) => !filters.value.type || of === filters.value.type).reduce((sum, { things }) => sum + things, 0))
/** `Queries` for `query`. */
const labelOf = (value: string) => {
  const many = counts.value.find(({ type: of }) => of === value)?.many ?? value
  return many.charAt(0).toUpperCase() + many.slice(1)
}
const choices = computed(() => choicesFrom(
  filters.value.type, listed.value && counts.value.map(({ type: value, things }) => ({ value, count: things })),
  { label: labelOf, order: counts.value.map(({ type: value }) => value) },
))
const shownLine = computed(() => {
  if (!rows.value.length) return ''
  if (matching.value > rows.value.length) return `The ${rows.value.length} last changed of ${matching.value}. Find the others by name.`
  return filtered.value ? `${matching.value} match${matching.value === 1 ? '' : 'es'}.` : ''
})
const none = computed(() => {
  if (filters.value.text) return `Nothing you wrote in ${name} matches “${visible(filters.value.text)}”`
  return filters.value.type ? `Nothing of this type in ${name} yet` : `Nothing you wrote in ${name} yet`
})

// asked once: what is promoted here goes through this page, which is made anew after it
const past = shallowRef<{ copies: Past[]; more: boolean }>({ copies: [], more: false })
useKept('past', past)
usePoll<{ copies: Past[]; more: boolean }>({
  ask: (signal) => get(inLevel(level, 'promote', 'before'), {}, signal),
  got: (answer) => { past.value = answer },
  every: () => null,
})

const archived = computed(() => start.value?.levels.find((each) => each.name === level)?.status === 'archived')
const picked = computed(() => work.value.picked)
const isPicked = (id: string) => picked.value.some((thing) => thing.id === id)
const pickedNames = computed(() => {
  const names = picked.value.slice(0, 3).map((thing) => visible(thing.name)).join(', ')
  const more = picked.value.length > 3 ? ` and ${picked.value.length - 3} more` : ''
  const changes = unsaved(work.value)
  return `${names}${more}${changes ? ` · ${counted(changes, 'copy', 'copies')} changed` : ''}`
})
const cannot = computed(() => {
  if (running.value) return running.value === 'scan' ? 'The scan still runs' : 'They are being copied'
  return picked.value.length ? null : 'Tick what you want to take with you first'
})
</script>

<template>
  <section class="page promote">
    <div>
      <PageTitle>Promote</PageTitle>
      <p class="muted lead">
        Take something you wrote in {{ name }} with you to Personal. toft first looks for what is {{ name }}’s
        in it, and nothing is copied until you have seen that and said yes.
      </p>
    </div>
    <div v-if="archived" class="none">
      <b>{{ name }} is archived, and you can still promote from it.</b> Promoting reads {{ name }} and changes nothing in it.
    </div>
    <div v-if="listed && !listed.answer.words" class="no-words">
      <span class="grow">
        <b>{{ name }} has no words to look for yet.</b> The scan knows its name, credentials, email addresses,
        IP addresses and hostnames, but not the names of its systems, projects and codes. Give it those first.
      </span>
      <RouterLink class="button" :to="pageIn(level, 'tenants', level)">Open its word list</RouterLink>
    </div>
    <div class="row">
      <label class="field grow">
        <ShapeIcon shape="search" />
        <input ref="textBox" v-model="text" type="search" aria-label="Find what you wrote" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Find what you wrote">
        <KeyHint act="filter" />
      </label>
      <ChoiceRow v-model="type" name="Type" act="type" :choices="choices" chips />
    </div>
    <div v-if="rows.length" class="scroll" :class="{ stale: loading }">
      <table class="written" :aria-label="`What you wrote in ${name}`">
        <thead><tr><th scope="col"><span class="hidden">Pick</span></th><th scope="col">What you wrote</th><th scope="col">Type</th><th scope="col">Last changed</th></tr></thead>
        <tbody>
          <tr v-for="thing in rows" :key="thing.id" :data-row="thing.id" :class="{ picked: isPicked(thing.id) }">
            <td><input :id="`pick-${thing.id}`" type="checkbox" :checked="isPicked(thing.id)" @change="promote.pick(thing)"></td>
            <td>
              <label class="strong" :class="{ mono: !isTitle(thing.type) }" :for="`pick-${thing.id}`">{{ visible(thing.name) }}</label>
              <div v-if="thing.description" class="muted under clamped">{{ visible(thing.description) }}</div>
            </td>
            <td>{{ visible(typeOf(thing)) }}</td>
            <td><TimeOf :at="thing.updated_at" /></td>
          </tr>
        </tbody>
      </table>
    </div>
    <EmptyState v-else-if="listed && !loading" :title="none">
      <KeyButton v-if="filtered" act="clearFilters" @press="clear">Show all</KeyButton>
      <span v-else>Your documents, saved queries and pipelines, presets and projects show here.</span>
    </EmptyState>
    <p v-else-if="!failure" class="muted">Asking for what you wrote in {{ name }}…</p>
    <p class="muted small">
      <span data-rest>{{ shownLine }}</span> Only what you wrote is listed. Lake tables, files in scopes, a project’s inputs and
      outputs, and runs are data: they never leave {{ name }}. Reading this page records no run.
    </p>
    <section v-if="past.copies.length && !filtered" class="group" data-rows="before">
      <h2>Promoted from {{ name }} before</h2>
      <div class="scroll">
        <table class="past" aria-label="What was promoted">
          <thead><tr><th scope="col">In Personal</th><th scope="col">Type</th><th scope="col">When</th></tr></thead>
          <tbody>
            <tr v-for="copy in past.copies" :key="copy.id" :data-row="copy.id">
              <td>
                <span class="named">
                  <LevelDot personal said />
                  <RouterLink v-if="copy.name !== null" :class="{ mono: !isTitle(copy.type) }" :to="openIn(level, copy)">{{ visible(copy.name) }}</RouterLink>
                  <span v-else class="muted mono">{{ visible(copy.id) }}</span>
                </span>
              </td>
              <td>{{ visible(typeOf(copy)) }}</td>
              <td><TimeOf :at="copy.made_at" /> · <RouterLink :to="pageIn(level, 'runs', copy.run_id)">its run</RouterLink></td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="past.more" class="muted small" data-rest>The last {{ past.copies.length }}. The run history of {{ name }} has the ones before, as far as it goes back.</p>
    </section>
    <div class="pick-bar">
      <span class="grow" role="status">
        <b>{{ picked.length ? `${counted(picked.length, 'thing')} picked` : 'Nothing picked yet.' }}</b>
        {{ ' ' }}<span class="muted">{{ picked.length ? pickedNames : 'Tick what you want to take with you.' }}</span>
      </span>
      <KeyButton v-if="picked.length" act="pickNone" @press="promote.empty">Pick none</KeyButton>
      <KeyButton act="scan" look="main" :unavailable="cannot" @press="emit('scan')">Scan them</KeyButton>
    </div>
  </section>
</template>
