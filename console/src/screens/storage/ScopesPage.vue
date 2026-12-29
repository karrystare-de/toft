<script setup lang="ts">
// Screen 33, Storage: every scope of a level with what it takes, and personal's beside a tenant's
// own, by filters. The rows are filtered here: the level's whole list is what the server gives.
import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { number, visible } from '../../text'
import { useKept } from '../../visits'
import CallBox from '../search/CallBox.vue'
import { useLook } from './doctor'
import { addressOf, answers, choicesOf, countAgain, oldestOf, ownerOf, PICKED, touch, useScopes, whyFixed } from './scopes'
import ScopeSize from './ScopeSize.vue'
import ScopeTags from './ScopeTags.vue'
import SizesNote from './SizesNote.vue'
import StorageHead from './StorageHead.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const storage = useScopes(props.level)
const doctor = useLook(props.level)
const { found, failure } = storage

const { filters, filtered, clear, one, typing } = useFilters(PICKED, ['text'])
const FACETS = [['kind', 'Kind', 'kind'], ['status', 'Status', 'status'], ['classification', 'Classification', 'classification']] as const
const chosen = Object.fromEntries(FACETS.map(([filter]) => [filter, one(filter)]))
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)

const all = computed(() => [...found.value?.scopes ?? [], ...found.value?.personal ?? []])
const personal = computed(() => new Set(found.value?.personal.map(({ id }) => id)))
const matching = computed(() => all.value.filter((scope) => answers(scope, filters.value)))
const PAGE = 100
const shown = shallowRef(PAGE)
useKept('shown', shown)
watch(filters, () => { shown.value = PAGE })
const rows = computed(() => matching.value.slice(0, shown.value).map((scope) => {
  const theirs = personal.value.has(scope.id)
  return { scope, theirs, fixed: whyFixed(scope, props.level, theirs ? 'personal' : props.level) }
}))
/** Nothing of the level's own is there, and the reader looks for no scope by a filter. */
const none = computed(() => !!found.value && !found.value.scopes.length && !(filtered.value && all.value.length))
const making = ref(false)
</script>

<template>
  <section class="page">
    <StorageHead :level="level" :storage="storage" :doctor="doctor">
      <KeyButton act="add" look="main" :unavailable="notActive(level)" @press="making = true"><ShapeIcon shape="plus" />New scope</KeyButton>
    </StorageHead>
    <CallBox v-if="making" :level="level" operation="storage.create" title="New scope" :filled="{}" stays :then="touch" @done="making = false" />
    <div class="row">
      <label class="field grow">
        <ShapeIcon shape="search" />
        <input ref="textBox" v-model="text" type="search" aria-label="Filter scopes" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Filter scopes by name or purpose">
        <KeyHint act="filter" />
      </label>
      <ChoiceRow v-for="[filter, called, act] in FACETS" :key="filter" v-model="chosen[filter]!.value" :name="called" :act="act" :choices="choicesOf(filter, all, filters)" chips named />
      <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear filters</KeyButton>
    </div>
    <EmptyState v-if="none" :title="`No scopes in ${name} yet`">
      <span v-if="!notActive(level)">A scope is a folder toft keeps for you: files, a project or a lake. Make one with New scope, or
        <TypedCommand :command="`--tenant ${level} storage create NAME`" />.</span>
    </EmptyState>
    <div v-if="rows.length" class="scroll">
      <table class="scopes" :aria-label="`Scopes of ${name}`">
        <thead>
          <tr><th v-for="head in ['Scope', 'Kind', 'Status', 'Classification', 'Owner', 'Size', 'Updated']" :key="head" scope="col">{{ head }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="{ scope, theirs, fixed } in rows" :key="scope.id" :data-row="scope.id">
            <td>
              <div class="named">
                <LevelDot v-if="theirs" personal said />
                <RouterLink class="mono" :title="scope.name.length > 60 ? visible(scope.name) : undefined" :to="pageIn(level, 'storage', 'scopes', addressOf(scope.name, theirs))">{{ visible(scope.name) }}</RouterLink>
                <span v-if="fixed && !theirs" class="lock" :title="fixed"><ShapeIcon shape="lock" /><span class="hidden">read-only here</span></span>
                <span v-if="scope.discard_problem" class="pill is-failed" title="toft could not remove it: its page and Doctor say how it goes">{{ visible(scope.discard_problem) }}</span>
              </div>
              <div v-if="scope.purpose" class="muted under clamped">{{ visible(scope.purpose) }}</div>
            </td>
            <td>{{ scope.kind }}</td>
            <td>{{ scope.status }}</td>
            <td><ScopeTags :scope="scope" only="classification" /></td>
            <td>{{ theirs ? 'Personal' : visible(ownerOf(scope)) }}</td>
            <td><ScopeSize :size="scope" /></td>
            <td class="muted"><TimeOf :at="scope.updated_at" /></td>
          </tr>
        </tbody>
      </table>
    </div>
    <EmptyState v-else-if="all.length" title="No scopes match these filters"><span>Clear them to see all {{ number(all.length) }}.</span></EmptyState>
    <p v-else-if="!found && !failure" class="muted">Asking for the scopes of {{ name }}…</p>
    <div v-if="matching.length > rows.length" class="row">
      <KeyButton act="showMore" @press="shown += PAGE">More scopes</KeyButton><span class="muted small" data-rest>{{ number(rows.length) }} of {{ number(matching.length) }} shown</span>
    </div>
    <SizesNote v-if="found && all.length" :left="found.left" :at="oldestOf(all)" @again="countAgain(level)" />
    <p class="muted small">
      A scope is one managed folder of a fixed kind, owned by one module or by you. One with a lock is
      read-only here: runtimes, the store and temp scopes are toft’s own, lakes are written by dataset
      only<template v-if="found?.personal.length">, and Personal’s are changed in Personal</template>.
    </p>
  </section>
</template>
