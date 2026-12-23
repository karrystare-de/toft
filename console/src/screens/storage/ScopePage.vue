<script setup lang="ts">
// One scope: what it is, its folders and files, and what its owner may do with it.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useFilters } from '../../filters'
import { labelOf, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import CallBox from '../search/CallBox.vue'
import type { Values } from '../search/form'
import FolderList from './FolderList.vue'
import { every, useCountAgain, whyFixed } from './scopes'
import ScopeSize from './ScopeSize.vue'
import ScopeTags from './ScopeTags.vue'
import type { OneScope } from './shapes'
import SizesNote from './SizesNote.vue'

const props = defineProps<{ level: string; scope: string }>()
const page = shallowRef<OneScope | null>(null)
useKept('scope', page)
const { failure, now } = usePoll<OneScope>({
  ask: (signal) => get(inLevel(props.level, 'storage', 'scopes', props.scope), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => every(page.value?.left ?? 0),
  own: 'failure',
})
const one = computed(() => page.value?.scope)
useTitle(() => one.value?.name)
const fixed = computed(() => (one.value && page.value ? whyFixed(one.value, props.level, page.value.level) : null))
const isTemp = computed(() => one.value?.kind === 'temp')
const countAgain = useCountAgain(props.level, now)

const folder = useTemplateRef('folder')
/** The folder that shows, in the scope. */
const { filters } = useFilters(['dir'] as const)
const facts = computed(() => {
  const of = one.value
  if (!of) return []
  return [
    ['Owner', of.owner ?? 'you (no module)'], ['Purpose', of.purpose ?? '–'], ...(of.alias ? [['Alias', of.alias]] : []),
    ...(of.made_for ? [['Made for', of.made_for]] : []), ['Level', labelOf(page.value?.level ?? props.level)],
    ['Made', wholeMoment(of.created_at)], ['Updated', wholeMoment(of.updated_at)], ['In commands', of.scoped_path + (page.value && page.value.level !== props.level ? ` with --tenant ${page.value.level}` : '')],
  ].map(([fact, value]) => [fact, visible(value ?? '')] as const)
})

const calling = shallowRef<{ operation: string; filled: Values } | null>(null)
const call = (operation: string, more: Values = {}) => { calling.value = { operation, filled: { scope: one.value?.name ?? '', ...more } } }
/** After a call: what there is now, and the size with it. */
const changed = () => Promise.all([countAgain(props.scope), folder.value?.now()])
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'storage')">Scopes</RouterLink><span>›</span><span class="mono">{{ visible(scope) }}</span>
    </div>
    <ErrorBox v-if="failure" :issue="failure" />
    <template v-if="one">
      <CallBox v-if="calling" :level="level" :operation="calling.operation" :filled="calling.filled" :then="changed" @done="calling = null" />
      <div class="row">
        <div class="row grow"><h1 class="mono">{{ visible(one.name) }}</h1><ScopeTags :scope="one" /></div>
        <template v-if="!fixed">
          <KeyButton keys="Alt+K" @press="call('storage.mark')">Mark…</KeyButton>
          <KeyButton keys="Alt+I" @press="call('storage.copy_in', filters.dir ? { path: filters.dir } : {})">Copy in…</KeyButton>
          <KeyButton keys="Alt+N" @press="call('storage.mkdir', { path: filters.dir ? `${filters.dir}/` : '' })">New folder…</KeyButton>
          <KeyButton keys="Alt+X" look="danger" @press="call('storage.trash')">Trash scope…</KeyButton>
        </template>
      </div>
      <div v-if="fixed" class="personal-note">{{ visible(fixed) }}</div>
      <ErrorBox v-if="one.discard_problem" :issue="{ code: one.discard_problem, message: 'toft could not remove this temp scope when its call was done', hint: one.fix }" />
      <div class="cards">
        <section class="card double" aria-label="Folders and files">
          <p v-if="isTemp" class="muted">What is in a temp scope is its call’s own, and does not show.</p>
          <FolderList v-else ref="folder" :level="level" :scope="scope" :name="one.name" :fixed="!!fixed" @trash="call('storage.trash', { path: $event })" />
        </section>
        <section class="card" aria-label="Scope">
          <h2>Scope</h2>
          <dl>
            <dt>Size</dt><dd><ScopeSize :size="one" /></dd>
            <template v-for="[fact, value] in facts" :key="fact"><dt>{{ fact }}</dt><dd>{{ value }}</dd></template>
          </dl>
          <SizesNote :left="page?.left ?? 0" :at="one.sized_at" @again="countAgain(scope)" />
        </section>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the scope…</p>
    <RouterLink v-else class="button" :to="pageIn(level, 'storage')">See the scopes of {{ visible(labelOf(level)) }}</RouterLink>
  </section>
</template>
