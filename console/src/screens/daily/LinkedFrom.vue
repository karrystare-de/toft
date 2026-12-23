<script setup lang="ts">
// What the log links to: each artifact once.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { endOf } from '../artifacts/address'
import type { ArtifactPage } from '../artifacts/shapes'
import { linkedFrom } from '../documents/backlinks'

/** `latest`: its last version, with which its links may be others. */
const props = defineProps<{ level: string; id: string; latest: number }>()
const page = shallowRef<ArtifactPage | null>(null)
usePoll<ArtifactPage>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => 30_000,
  key: () => props.latest,
})
const all = computed(() => linkedFrom(page.value?.links ?? []))
</script>

<template>
  <section class="card">
    <h2>Linked from this log</h2>
    <div v-for="one in all" :key="one.id" class="row tight">
      <LevelDot v-if="level !== 'personal' && one.id.startsWith('personal:')" personal />
      <span v-if="one.status === 'unread'" class="grow">{{ visible(one.id) }}</span>
      <RouterLink v-else class="grow" :to="endOf(level, one)">{{ visible(one.name || one.id) }}</RouterLink>
      <StatusPill v-if="one.status !== 'active' && one.status !== 'unread'" :status="one.status" />
      <span v-else-if="one.end_type !== '-'" class="muted small">{{ visible(one.kind ?? one.end_type) }}</span>
    </div>
    <p v-if="!all.length" class="muted small">{{ page ? 'Nothing yet. A title between two brackets links to it: [[title]].' : 'Looking for its links…' }}</p>
  </section>
</template>
