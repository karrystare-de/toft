<script setup lang="ts">
// Screen 18 with no design named: the one that was changed last.
import { ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import type { Library } from './shapes'

const props = defineProps<{ level: string }>()
const router = useRouter()
const none = ref(false)
usePoll<Library>({
  ask: (signal) => get(inLevel(props.level, 'designs'), { limit: 1 }, signal),
  got: ({ designs: [last] }) => {
    none.value = !last
    if (last) void router.replace(pageIn(props.level, 'design', last.id))
  },
  every: () => null,
})
</script>

<template>
  <section class="page">
    <h1>Design page</h1>
    <EmptyState v-if="none" title="No design to open yet">
      <span>This opens the design that was changed last. A new one starts from a template.</span>
      <RouterLink class="button main" :to="pageIn(level, 'designs', 'new')">New design</RouterLink>
    </EmptyState>
    <p v-else class="muted">Opening the design that was changed last…</p>
  </section>
</template>
