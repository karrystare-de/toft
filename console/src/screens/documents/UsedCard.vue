<script setup lang="ts">
// Beside the Knowledge home's list: what is pinned in the level and what was opened last in it, of any
// type, as Ctrl+K has them before a letter is typed.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { inWords, visible } from '../../text'
import { isToldBy, openIn } from '../artifacts/address'
import { openedOf, pinnedOf, stateOf } from '../artifacts/saved'
import type { Kept, Saved } from '../artifacts/shapes'
import { tellVisit } from '../artifacts/visit'

const props = defineProps<{ level: string; saved: Saved }>()
const PINS = 12
const RECENT = 8
const pins = computed(() => pinnedOf(props.saved))
const parts = computed(() => [
  { name: 'Pinned', all: pins.value.slice(0, PINS), isPinned: true }, { name: 'Opened last', all: openedOf(props.saved, RECENT), isPinned: false },
].filter(({ all, isPinned }) => isPinned || all.length))
const nameOf = ({ name }: Kept) => visible(name.replace(/^personal:/, ''))
const isPersonals = ({ id }: Kept) => id.startsWith('personal:')
const told = (one: Kept) => { if (isToldBy(props.level, one)) tellVisit(props.level, one.id) }
</script>

<template>
  <aside class="activity" aria-label="Pinned and opened last">
    <section class="card used">
      <template v-for="{ name, all, isPinned } in parts" :key="name">
        <h2>{{ name }}</h2>
        <ul v-if="all.length" class="recent">
          <li v-for="one in all" :key="one.id">
            <RouterLink :to="openIn(level, one)" @click="told(one)">{{ nameOf(one) }}</RouterLink>
            <span class="row tight muted small">
              <LevelDot v-if="isPersonals(one)" personal said />{{ visible(one.kind ?? inWords(one.type)) }}
              <template v-if="!isPinned">· <TimeOf :at="one.at" /></template>
              <span v-if="one.gone" class="pill">{{ stateOf(one) }}</span>
              <StatusPill v-else-if="one.status !== 'active'" :status="one.status" />
            </span>
          </li>
        </ul>
        <p v-else class="muted small">Nothing yet. <b>Pin</b> <KeyHint act="pin" said /> on the page of a document, a query, a table or a task puts it here, and first in Ctrl+K.</p>
        <p v-if="isPinned && pins.length > PINS" class="muted small">{{ pins.length - PINS }} more are pinned: Ctrl+K has them all.</p>
      </template>
    </section>
  </aside>
</template>
