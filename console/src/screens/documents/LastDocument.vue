<script setup lang="ts">
// The document page with no document named: the one that was changed last.
import { ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { openIn } from '../artifacts/address'
import type { Found } from './shapes'

const props = defineProps<{ level: string }>()
const router = useRouter()
const none = ref(false)
usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'documents'), { limit: 1 }, signal),
  got: ({ documents: [last] }) => {
    none.value = !last
    if (last) void router.replace(openIn(props.level, { ...last, type: 'document' }))
  },
  every: () => null,
})
</script>

<template>
  <section class="page">
    <h1>Document page</h1>
    <EmptyState v-if="none" title="No document to open yet">
      <span>This opens the document that was changed last. The Knowledge home makes the first one.</span>
      <RouterLink class="button main" :to="pageIn(level, 'knowledge')">Knowledge home</RouterLink>
    </EmptyState>
    <p v-else class="muted">Opening the document that was changed last…</p>
  </section>
</template>
