<script setup lang="ts">
// Beside the Knowledge home's list: the two lists that stand at the top of the menu, which may be folded.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeptLink from '../../components/KeptLink.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { screenIn } from '../../goto'
import { usePages } from '../../pages'
import { calledIn, isPersonals, keyOf, useQuicks, wordOf } from '../../quicks'
import { RECENT } from '../../screens'
import { number } from '../../text'

const props = defineProps<{ level: string }>()
usePages(() => props.level, { again: true })
const quicks = useQuicks(() => props.level)
const parts = computed(() => [
  { name: 'Pinned', all: quicks.value?.pins ?? [], isPinned: true }, { name: 'Recent', all: quicks.value?.recent ?? [], isPinned: false },
].filter(({ all, isPinned }) => isPinned || all.length))
</script>

<template>
  <aside class="activity" aria-label="Pinned and recent">
    <section class="card used">
      <template v-for="{ name, all, isPinned } in parts" :key="name">
        <h2>{{ name }}</h2>
        <ul v-if="all.length" class="recent">
          <li v-for="one in all" :key="keyOf(one)">
            <KeptLink :level="level" :one="one">{{ calledIn(one) }}</KeptLink>
            <span class="row tight muted small">
              <LevelDot v-if="isPersonals(one)" personal said />{{ wordOf(one) }}
              <template v-if="!isPinned">· <TimeOf :at="one.at" /></template>
              <span v-if="one.gone" class="pill">gone</span>
              <StatusPill v-else-if="one.status !== 'active'" :status="one.status" />
            </span>
          </li>
        </ul>
        <p v-else class="muted small">{{ quicks ? 'Nothing yet.' : 'It is not known yet.' }} <KeyHint act="pin" said /> on any page puts it here, in the menu and first in Ctrl+K.</p>
      </template>
      <p v-if="quicks?.opened" class="small"><RouterLink :to="screenIn(level, RECENT)">All of them</RouterLink> <span class="muted">{{ number(quicks.opened) }}</span></p>
    </section>
  </aside>
</template>
