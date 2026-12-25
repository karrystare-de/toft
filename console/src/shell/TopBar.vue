<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { LEVELS } from '../acts'
import KeyButton from '../components/KeyButton.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { labelOf, pageIn, start } from '../levels'
import { FIRST, screenAt } from '../screens'
import { placeOf } from '../looking'
import { beside, openTab } from '../tabs'
import { visible } from '../text'
import RunningNow from './RunningNow.vue'

defineProps<{ level: string | null; known: boolean }>()
const emit = defineEmits<{ search: []; beside: []; other: [] }>()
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
/** The same screen in another level: its first page, as a run or a filter is of its own level. */
function go(level: string | null): void {
  const path = route.path.split('/').slice(level === null || route.path.startsWith('/l/') ? 3 : 2)
  const screen = screenAt(path.join('/'))
  void router.push(pageIn(level, (screen ?? FIRST).path))
}
</script>

<template>
  <header>
    <div class="row tight">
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
      <template v-for="(one, at) in levels" :key="one.name">
        <KeyButton
          v-bind="LEVELS[at] ? { act: LEVELS[at] } : { alike: true }" look="segment" tip
          :current="one.name === level" @press="go(one.name)"
        >
          {{ visible(labelOf(one.name)) }}<span v-if="one.status !== 'active'" class="muted"> {{ visible(one.status) }}</span>
        </KeyButton>
      </template>
      <KeyButton act="global" look="segment" tip :current="level === null" @press="go(null)">Global</KeyButton>
    </div>
    <KeyButton act="search" look="search" @press="emit('search')">
      <ShapeIcon shape="search" /><span class="grow">Search and commands</span>
    </KeyButton>
    <KeyButton act="capture" unavailable="Not built yet: quick capture">
      <ShapeIcon shape="plus" />Capture
    </KeyButton>
    <RunningNow v-if="level && known" :key="level" :level="level" />
    <RouterLink v-else-if="!level" class="running" to="/global">Global shows counts only</RouterLink>
  </header>
</template>
