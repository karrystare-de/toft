<script setup lang="ts">
// The head of the two pages of Queries: what a level has, a new query, and the tabs, the Scratch
// page first.
import { computed, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import PageTitle from '../../components/PageTitle.vue'
import { labelOf, notActive, pageIn } from '../../levels'
import { many, number, visible } from '../../text'
import NewQuery from './NewQuery.vue'
import type { Library } from './shapes'

const props = defineProps<{
  level: string
  library: Library | null
  /** Whether a new query is what the page is for. */
  main?: boolean
  /** Whether something on the page has the key of a new query now: its button goes without. */
  taken?: boolean
}>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const fixed = computed(() => notActive(props.level))
const says = computed(() => {
  const now = props.library
  if (!now) return `The queries of ${name.value}.`
  const own = `${many(now.own, 'query', 'queries')} of ${name.value}`
  return props.level === 'personal' ? `${own}. Every tenant sees them, read-only.` : `${own}, and ${number(now.personal)} of Personal’s, read-only here.`
})
const making = ref(false)
function made(query: string): void {
  making.value = false
  void router.push(pageIn(props.level, 'queries', query))
}
</script>

<template>
  <div class="row">
    <div class="grow">
      <PageTitle>Queries</PageTitle>
      <div class="muted">{{ says }}</div>
    </div>
    <KeyButton v-if="taken" alike :unavailable="fixed" @press="making = true">New query…</KeyButton>
    <KeyButton v-else act="add" :look="main ? 'main' : 'plain'" :unavailable="fixed" @press="making = true">New query…</KeyButton>
    <NewQuery v-if="making" :level="level" @cancel="making = false" @done="made" />
  </div>
  <div class="tabs">
    <RouterLink :to="pageIn(level, 'scratch')">Scratch</RouterLink>
    <RouterLink :to="pageIn(level, 'queries')">Saved queries <span class="count">{{ library ? library.own + (level === 'personal' ? 0 : library.personal) : '' }}</span></RouterLink>
  </div>
</template>
