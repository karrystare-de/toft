<script setup lang="ts">
// What links to a document: each artifact once, with how it links when it does more than name it.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import { visible } from '../../text'
import { endOf } from '../artifacts/address'
import { backlinksOf } from './backlinks'
import type { Link } from '../artifacts/shapes'

const PAGE = 100
const props = defineProps<{ level: string; moreKeys: string; links: Link[] | null }>()
const all = computed(() => backlinksOf(props.links ?? []))
const limit = ref(PAGE)
const isPersonals = (id: string) => props.level !== 'personal' && id.startsWith('personal:')
</script>

<template>
  <p v-if="!links" class="muted small">Looking for what links here…</p>
  <p v-else-if="!all.length" class="muted small">Nothing links here yet. A document does once its text has this one’s title between two brackets: [[title]].</p>
  <template v-else>
    <p class="muted small">Places that link here.</p>
    <ul class="backlinks">
      <li v-for="one in all.slice(0, limit)" :key="one.id">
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
      </li>
    </ul>
    <KeyButton v-if="all.length > limit" :keys="moreKeys" small @press="limit += 10 * PAGE">Show more ({{ all.length - limit }})</KeyButton>
  </template>
</template>
