<script setup lang="ts">
// The menu at Global: the pages that are its own, then the levels, as what one does here is mostly to go into
// one. It has no groups, and no Pinned or Recent: all that it has is here already.
import { computed } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ACTS, LEVELS } from '../acts'
import LevelSquare from '../components/LevelSquare.vue'
import { openLevel, sameIn, screenIn } from '../goto'
import { shownKeys } from '../keys'
import { labelOf, type Level, start } from '../levels'
import { byClick } from '../links'
import { AT_GLOBAL, type Screen } from '../screens'
import { visible } from '../text'
import { toneOf } from '../tones'
import { saidOf } from './going'

/** `open`: the screen of the page that is open. */
defineProps<{ open: Screen | undefined }>()
const [route, router] = [useRoute(), useRouter()]
/** The key that opens it, as the others stand in the menu: `Alt 2`. One past the ninth has none. */
const keysOf = ({ number }: Level) => shownKeys(ACTS[LEVELS[number - 1] as keyof typeof ACTS] ?? '').join(' ')
const isActive = ({ status }: Level) => status === 'active'
/** Those that can't be changed are last. */
const levels = computed(() => {
  const all = start.value?.levels ?? []
  return [...all.filter(isActive), ...all.filter((one) => !isActive(one))]
})
</script>

<template>
  <div>
    <RouterLink v-for="{ screen, label } in AT_GLOBAL" :key="label" class="nav" :to="screenIn(null, screen)" :title="screen.go && saidOf(screen.go)" :aria-current="screen === open ? 'page' : undefined">
      <span class="nav-label">{{ label }}</span><span class="go-key" aria-hidden="true">{{ screen.go }}</span>
    </RouterLink>
  </div>
  <div role="group" aria-labelledby="menu-levels">
    <div id="menu-levels" class="menu-name">Levels</div>
    <a v-for="one in levels" :key="one.name" class="nav" :class="{ later: !isActive(one) }" :href="sameIn(one.name, route.path)" @click="byClick(() => openLevel(router, one.name, null))($event)">
      <LevelSquare :of="one" /><span class="nav-label" :class="isActive(one) ? ['level-name', toneOf(one)] : undefined">{{ visible(labelOf(one.name)) }}</span>
      <span v-if="!isActive(one)" class="muted">{{ ' ' }}{{ visible(one.status) }}</span>
      <span v-if="keysOf(one)" class="go-key is-alt" aria-hidden="true">{{ keysOf(one) }}</span>
    </a>
  </div>
</template>
