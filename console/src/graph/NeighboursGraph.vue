<script setup lang="ts">
// The graph on an artifact's own page: what it links to and what links to it, and the links between
// those. It asks once the page around it is there, so no page waits for it.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import { pageIn, withQuery } from '../levels'
import { usePoll } from '../poll'
import { openIn } from '../screens/artifacts/address'
import { visible } from '../text'
import { useKept } from '../visits'
import GraphPicture from './GraphPicture.vue'
import GraphSign from './GraphSign.vue'
import { countOf, type GraphAnswer } from './shapes'

const props = defineProps<{
  level: string
  id: string
  name: string
  /** What the page knows of its links: when that changes, the graph is asked for again at once. */
  links: readonly object[] | null
}>()
const MOST = 60 // artifacts in a picture of this size
const found = shallowRef<GraphAnswer | null>(null)
useKept('graph', found)
const { failure } = usePoll<GraphAnswer>({
  ask: (signal) => get(inLevel(props.level, 'graph'), { id: props.id, limit: MOST }, signal),
  got: (answer) => { if (JSON.stringify(answer) !== JSON.stringify(found.value)) found.value = answer }, // the same is not drawn again
  every: () => 15_000,
  key: () => JSON.stringify(props.links),
  own: 'failure',
})
const near = computed(() => Math.max((found.value?.nodes.length ?? 0) - 1, 0))
const all = computed(() => countOf(found.value?.counts ?? [], 'total') - 1)
const middle = computed(() => found.value?.nodes[0]?.id ?? null) // the one asked for comes first
const types = computed(() => (found.value?.counts ?? []).flatMap(({ filter, value }) => (filter === 'link_type' && value !== null ? [value] : [])))
const picked = ref<string | null>(null)
const router = useRouter()
const whole = computed(() => withQuery(pageIn(props.level, 'graph'), { near: props.id }))
</script>

<template>
  <ErrorBox v-if="failure && !found" :issue="failure" />
  <p v-else-if="!found" class="muted small">Asking for what is linked to it…</p>
  <p v-else-if="!near" class="muted small">
    No other artifact is linked to it yet. Add a link, or type its name between two brackets in a document: [[{{ visible(name) }}]].
  </p>
  <template v-else>
    <div class="graph-box is-local">
      <GraphPicture
        v-model:picked="picked" :label="`${visible(name)} and its neighbours`" :nodes="found.nodes" :links="found.links" :middle="middle"
        :picture="`${level}/${id}/page`" @open="(node) => node.id === middle || router.push(openIn(level, node))"
      />
    </div>
    <div class="graph-types">
      <span v-for="type in types" :key="type"><GraphSign :link="type" /> {{ visible(type) }}</span>
    </div>
    <p class="muted small">
      <template v-if="near < all">{{ near }} of its {{ all }} neighbours show here. </template>Press one twice to open it; with the keyboard, the arrows go to one and Enter opens it.
    </p>
  </template>
  <RouterLink class="small" :to="whole">Open in the knowledge graph</RouterLink>
</template>
