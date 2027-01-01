<script setup lang="ts">
// Beside the Knowledge home's list: what is pinned in the level and what was opened last in it, of any
// type, as Ctrl+K has them before a letter is typed.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { sortOf, stateOf, type Thing, thingsOf, usePages } from '../../pages'
import { inWords, visible } from '../../text'
import { openIn } from '../artifacts/address'

const props = defineProps<{ level: string }>()
const RECENT = 8
const { pages } = usePages(() => props.level, { again: true })
const parts = computed(() => [
  { name: 'Pinned', all: thingsOf(pages.value?.pins ?? []), isPinned: true }, { name: 'Opened last', all: thingsOf(pages.value?.recent ?? []).slice(0, RECENT), isPinned: false },
].filter(({ all, isPinned }) => isPinned || all.length))
const nameOf = ({ name }: Thing) => visible(name.replace(/^personal:/, ''))
const isPersonals = ({ id }: Thing) => id.startsWith('personal:')
</script>

<template>
  <aside class="activity" aria-label="Pinned and opened last">
    <section class="card used">
      <template v-for="{ name, all, isPinned } in parts" :key="name">
        <h2>{{ name }}</h2>
        <ul v-if="all.length" class="recent">
          <li v-for="one in all" :key="one.id">
            <RouterLink :to="openIn(level, one)">{{ nameOf(one) }}</RouterLink>
            <span class="row tight muted small">
              <LevelDot v-if="isPersonals(one)" personal said />{{ visible(one.kind ?? inWords(sortOf(one))) }}
              <template v-if="!isPinned">· <TimeOf :at="one.at" /></template>
              <span v-if="one.gone" class="pill">{{ stateOf(one) }}</span>
              <StatusPill v-else-if="one.status !== 'active'" :status="one.status" />
            </span>
          </li>
        </ul>
        <p v-else class="muted small">Nothing yet. <b>Pin</b> <KeyHint act="pin" said /> on the page of a document, a query, a table or a task puts it here, and first in Ctrl+K.</p>
      </template>
    </section>
  </aside>
</template>
