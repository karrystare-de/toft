<script setup lang="ts">
// What links to a document: each artifact once, with how it links when it does more than name it, and
// of a document the sentence around each link.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import PlaceLines from '../../components/PlaceLines.vue'
import StatusPill from '../../components/StatusPill.vue'
import { usePoll } from '../../poll'
import { number, visible } from '../../text'
import { endOf } from '../artifacts/address'
import { backlinksOf } from './backlinks'
import type { Link } from '../artifacts/shapes'
import type { Backlinks } from './shapes'

const PAGE = 100
const props = defineProps<{ level: string; id: string; links: Link[] | null }>()
const all = computed(() => backlinksOf(props.links ?? []))
const limit = ref(PAGE)
const shown = computed(() => all.value.slice(0, limit.value))
const said = shallowRef<Backlinks['sources']>({})
/** The documents whose text links here, of those that show, some at a time as the server takes them. */
const texts = computed(() => shown.value.filter(({ end_type, status, isNamed }) => isNamed && end_type === 'document' && status !== 'unread').map(({ id }) => id))
usePoll<Backlinks['sources'][]>({
  ask: async (signal) => {
    const parts = Array.from({ length: Math.ceil(texts.value.length / PAGE) }, (_, at) => texts.value.slice(at * PAGE, (at + 1) * PAGE))
    const found: Backlinks['sources'][] = []
    for (const sources of parts) found.push((await post<Backlinks>(inLevel(props.level, 'documents', props.id, 'backlinks'), { sources }, { signal })).sources)
    return found
  },
  got: (found) => { said.value = Object.assign({}, ...found) as Backlinks['sources'] },
  every: () => 30_000,
  key: () => texts.value.join(),
})
const isPersonals = (id: string) => props.level !== 'personal' && id.startsWith('personal:')
</script>

<template>
  <p v-if="!links" class="muted small">Looking for what links here…</p>
  <p v-else-if="!all.length" class="muted small">Nothing links here yet. A document does once its text has this one’s title between two brackets: [[title]].</p>
  <template v-else>
    <p class="muted small">Places that link here, with the sentence around each link as each text was last saved.</p>
    <ul class="backlinks">
      <li v-for="one in shown" :key="one.id">
        <span class="row tight">
          <LevelDot v-if="isPersonals(one.id)" personal />
          <span v-if="one.status === 'unread'" class="grow">{{ visible(one.id) }}</span>
          <RouterLink v-else class="grow" :to="endOf(level, one)">{{ visible(one.name || one.id) }}</RouterLink>
          <span v-if="one.end_type !== '-'" class="muted small">{{ visible(one.kind ?? one.end_type) }}</span>
        </span>
        <span v-if="one.types.length || one.status !== 'active'" class="row tight">
          <span v-for="type in one.types" :key="type" class="link-type">{{ visible(type) }}</span>
          <span v-if="one.status === 'unread'" class="muted small">its level could not be read</span>
          <StatusPill v-else-if="one.status !== 'active'" :status="one.status" />
        </span>
        <PlaceLines v-if="said[one.id]" v-bind="said[one.id]!" />
      </li>
    </ul>
    <KeyButton v-if="all.length > limit" act="showMore" small @press="limit += 10 * PAGE">Show more ({{ number(all.length - limit) }})</KeyButton>
  </template>
</template>
