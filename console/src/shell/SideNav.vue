<script setup lang="ts">
import { computed, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import KeyHint from '../components/KeyHint.vue'
import { pageIn, start } from '../levels'
import { GLOBAL, GROUPS, RUNS, type Screen, screenAt, STORAGE } from '../screens'
import { askFound, foundIn } from './findings'
import { running } from './running'

const props = defineProps<{ level: string | null }>()
const route = useRoute()

const open = computed(() => {
  const path = route.path.startsWith('/global')
    ? route.path.split('/').slice(2).join('/') || GLOBAL.path
    : route.path.split('/').slice(3).join('/')
  return screenAt(path)
})
const groups = [...GROUPS, { name: 'Global', open: true, screens: [GLOBAL] }]
/** A screen in the level, or in Global, which says to pick one. */
const address = (screen: Screen) => (screen === GLOBAL ? pageIn(null) : pageIn(props.level, screen.path))
watch(() => start.value?.levels.find(({ name }) => name === props.level)?.name, (level) => {
  if (level && !foundIn.has(level)) void askFound(level)
}, { immediate: true })
const found = computed(() => (props.level ? foundIn.get(props.level) : 0))
</script>

<template>
  <nav aria-label="toft console">
    <div class="brand">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <rect x="2" y="2" width="20" height="20" rx="6" /><path d="M7 9h10M7 13h6M7 17h8" />
      </svg>
      <b>toft</b><span class="muted">console</span>
    </div>
    <details v-for="group in groups" :key="group.name" :open="group.open || group.screens.includes(open!)">
      <summary>{{ group.name }}<span class="count">{{ group.screens.length }}</span></summary>
      <RouterLink
        v-for="screen in group.screens" :key="screen.path" class="nav" :class="{ later: !screen.pages }"
        :to="address(screen)" :aria-current="screen === open ? 'page' : undefined"
      >
        <span class="number">{{ screen.number }}</span><span class="nav-label">{{ screen.label }}</span>
        <span v-if="!screen.pages" class="hidden">(not built yet)</span>
        <span v-else-if="screen === RUNS && running" class="badge">{{ running }}<span class="hidden"> running</span></span>
        <span v-else-if="screen === STORAGE && found" class="badge">{{ found }}<span class="hidden"> found by Doctor</span></span>
      </RouterLink>
    </details>
    <p class="muted nav-note"><KeyHint act="keys" said /> shows the keys of this page.</p>
    <p class="muted nav-note">Screens in grey are not built yet.</p>
  </nav>
</template>
