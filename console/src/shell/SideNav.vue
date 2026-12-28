<script setup lang="ts">
import { computed, nextTick, onMounted, ref, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import KeyHint from '../components/KeyHint.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { screenIn } from '../goto'
import { leave, leftOpen, narrow, turnMenu } from '../menu'
import { GLOBAL, type Group, GROUPS, RUNS, screenAt, STORAGE } from '../screens'
import { foundIn } from './findings'
import LookSwitch from './LookSwitch.vue'
import { going, saidOf } from './going'
import { running } from './running'

const props = defineProps<{ level: string | null }>()
const route = useRoute()

const open = computed(() => {
  const path = route.path.startsWith('/global')
    ? route.path.split('/').slice(2).join('/') || GLOBAL.path
    : route.path.split('/').slice(3).join('/')
  return screenAt(path)
})
const groups: Group[] = [...GROUPS, { name: 'Global', open: true, screens: [GLOBAL] }]
/** The group of the screen the reader is on shows it, unless they closed it since they came there. */
const closedHere = ref(false)
watch(open, () => { closedHere.value = false })
const isHere = (group: Group) => !!open.value && group.screens.includes(open.value)
const isOpen = (group: Group) => (isHere(group) ? !closedHere.value : leftOpen(props.level, group.name) ?? group.open)
/** The browser would turn it by itself, and Vue once more. One that finding in the page opened is open. */
function turn(group: Group, { currentTarget }: Event): void {
  const box = (currentTarget as HTMLElement).parentElement as HTMLDetailsElement
  const opens = !box.open
  if (isHere(group)) closedHere.value = !opens
  leave(props.level, group.name, opens, group.open)
  box.open = opens
}
const found = computed(() => (props.level ? foundIn.get(props.level) : 0))

/** It scrolls by itself: the screen one is on is in sight in it. */
const nav = useTemplateRef('nav')
const reveal = () => nav.value?.querySelector('[aria-current=page]')?.scrollIntoView?.({ block: 'nearest' })
onMounted(reveal)
watch(open, () => nextTick(reveal))
</script>

<template>
  <nav ref="nav" class="side-menu" aria-label="toft console" :class="{ lit: going !== null }">
    <div class="brand">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <rect x="2" y="2" width="20" height="20" rx="6" /><path d="M7 9h10M7 13h6M7 17h8" />
      </svg>
      <b>toft</b><span class="muted grow">console</span>
      <KeyButton act="foldMenu" look="icon" small :label="narrow ? 'Close the menu' : 'Fold the menu'" data-turns-menu @press="turnMenu">
        <ShapeIcon shape="menu" />
      </KeyButton>
    </div>
    <details v-for="group in groups" :key="group.name" :open="isOpen(group)">
      <summary @click.prevent="turn(group, $event)">{{ group.name }}<span class="count">{{ group.screens.length }}</span></summary>
      <RouterLink
        v-for="screen in group.screens" :key="screen.path" class="nav" :class="{ later: !screen.pages }"
        :to="screenIn(level, screen)" :title="screen.go && saidOf(screen.go)" :aria-current="screen === open ? 'page' : undefined"
      >
        <span class="number">{{ screen.number }}</span><span class="nav-label">{{ screen.label }}</span>
        <span v-if="!screen.pages" class="hidden">(not built yet)</span>
        <span v-else-if="screen === RUNS && running" class="badge">{{ running }}<span class="hidden"> running</span></span>
        <span v-else-if="screen === STORAGE && found" class="badge">{{ found }}<span class="hidden"> found by Doctor</span></span>
        <span v-if="screen.go" class="go-key" aria-hidden="true">{{ screen.go }}</span>
      </RouterLink>
    </details>
    <LookSwitch />
    <p class="muted nav-note"><KeyHint act="keys" said /> shows the keys of this page.</p>
    <p class="muted nav-note">Press G, then the letter. Screens in grey are not built yet.</p>
  </nav>
</template>
