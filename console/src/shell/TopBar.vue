<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { screenIn } from '../goto'
import { type Level, levelNamed, start } from '../levels'
import { FIRST, screenAt } from '../screens'
import { capturing } from '../screens/inbox/capturing'
import { placeOf } from '../looking'
import { fold, folded } from '../menu'
import { beside, goToLevel, openTab } from '../tabs'
import { visible } from '../text'
import { toneOf } from '../tones'
import ArchivedLevels from './ArchivedLevels.vue'
import LevelButton from './LevelButton.vue'
import RunningNow from './RunningNow.vue'

const props = defineProps<{ level: string | null; known: boolean }>()
const emit = defineEmits<{ search: []; capture: []; beside: []; other: [] }>()
const router = useRouter()
const route = useRoute()

const back = ref(false)
const forward = ref(false)
const look = () => {
  back.value = !!window.history.state?.back
  forward.value = !!window.history.state?.forward
}
look()
router.afterEach(look)

const levels = computed(() => start.value?.levels ?? [])
const isArchived = ({ status }: Level) => status !== 'active'
/** Those that stand in the row: an archived one only while it is open. */
const inRow = computed(() => levels.value.filter((one) => !isArchived(one) || one.name === props.level))
const archived = computed(() => levels.value.filter(isArchived))
/** Another level is gone to where it was left, and at the same screen when it was not open yet; the one
 * the reader is in, at the list of their screen, as a run is one of its own level. */
function go(level: string | null): void {
  const path = route.path.split('/').slice(level === null || route.path.startsWith('/l/') ? 3 : 2)
  const list = screenIn(level, screenAt(path.join('/')) ?? FIRST)
  if (level === props.level) void router.push(list)
  else goToLevel(router, level, list)
}
</script>

<template>
  <header :class="toneOf(level === null ? null : levelNamed(level))">
    <div class="row tight">
      <KeyButton act="foldMenu" look="icon" :label="folded ? 'Open the menu' : 'Fold the menu'" @press="fold(!folded)">
        <ShapeIcon shape="menu" />
      </KeyButton>
      <KeyButton act="back" look="icon" label="Back" :unavailable="back ? null : 'Nothing to go back to'" @press="router.back()">
        <ShapeIcon shape="back" />
      </KeyButton>
      <KeyButton act="forward" look="icon" label="Forward" :unavailable="forward ? null : 'Nothing to go forward to'" @press="router.forward()">
        <ShapeIcon shape="forward" />
      </KeyButton>
      <KeyButton act="newTab" look="icon" label="Open this page in a new tab" @press="openTab(router, placeOf(route, router))">
        <ShapeIcon shape="tab" />
      </KeyButton>
      <KeyButton act="beside" look="icon" :on="!!beside" :label="beside ? 'Close the page beside' : 'Open this page beside it too'" @press="emit('beside')">
        <ShapeIcon shape="beside" />
      </KeyButton>
      <KeyButton v-if="beside" act="otherSide" small @press="emit('other')">Other side</KeyButton>
    </div>
    <div class="segments" role="group" aria-label="Level">
      <LevelButton v-for="one in inRow" :key="one.name" :of="one" in-row :current="one.name === level" @go="go">
        <span v-if="isArchived(one)" class="muted">{{ visible(one.status) }}</span>
      </LevelButton>
      <ArchivedLevels v-if="archived.length" :levels="archived" :current="level" @go="go" />
      <LevelButton :of="null" in-row :current="level === null" @go="go" />
    </div>
    <KeyButton act="search" look="search" @press="emit('search')">
      <ShapeIcon shape="search" /><span class="grow">Search<span class="and-more"> and commands</span></span>
    </KeyButton>
    <KeyButton act="capture" anywhere :key-when="() => !capturing" :unavailable="known ? null : 'There is no such level'" @press="emit('capture')">
      <ShapeIcon shape="plus" />Capture
    </KeyButton>
    <RunningNow v-if="level && known" :key="level" :level="level" />
    <RouterLink v-else-if="!level" class="running" to="/global">Global shows counts only</RouterLink>
  </header>
</template>
