<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { labelOf, start } from '../levels'
import { screenAt } from '../screens'
import { visible } from '../text'
import RunningNow from './RunningNow.vue'

defineProps<{ level: string | null; known: boolean }>()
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
  const to = screen?.path ?? 'runs'
  void router.push(level === null ? `/global/${to}` : `/l/${encodeURIComponent(level)}/${to}`)
}
</script>

<template>
  <header>
    <div class="row tight">
      <KeyButton keys="Alt+ArrowLeft" look="icon" label="Back" :unavailable="back ? null : 'Nothing to go back to'" @press="router.back()">
        <ShapeIcon shape="back" />
      </KeyButton>
      <KeyButton keys="Alt+ArrowRight" look="icon" label="Forward" :unavailable="forward ? null : 'Nothing to go forward to'" @press="router.forward()">
        <ShapeIcon shape="forward" />
      </KeyButton>
    </div>
    <div class="segments" role="group" aria-label="Level">
      <template v-for="(one, at) in levels" :key="one.name">
        <KeyButton
          v-bind="at < 9 ? { keys: `Alt+${at + 1}` } : { alike: true }" look="segment" tip
          :on="one.name === level" @press="go(one.name)"
        >
          {{ visible(labelOf(one.name)) }}<span v-if="one.status !== 'active'" class="muted"> {{ visible(one.status) }}</span>
        </KeyButton>
      </template>
      <KeyButton keys="Alt+0" look="segment" tip :on="level === null" @press="go(null)">Global</KeyButton>
    </div>
    <KeyButton keys="Ctrl+K" look="search" unavailable="Not built yet: search and commands">
      <ShapeIcon shape="search" /><span class="grow">Search and commands</span>
    </KeyButton>
    <KeyButton keys="Ctrl+Shift+Space" unavailable="Not built yet: quick capture">
      <ShapeIcon shape="plus" />Capture
    </KeyButton>
    <RunningNow v-if="level && known" :key="level" :level="level" />
    <RouterLink v-else-if="!level" class="running" to="/global">Global shows counts only</RouterLink>
  </header>
</template>
