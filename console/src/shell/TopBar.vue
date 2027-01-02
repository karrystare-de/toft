<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useTemplateRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { openLevel } from '../goto'
import { useKey } from '../keys'
import { levelNamed, start } from '../levels'
import { capturing, goesOn } from '../screens/inbox/capturing'
import { placeOf } from '../looking'
import { drawer, folded, narrow, turnMenu } from '../menu'
import { beside, openTab } from '../tabs'
import { toneOf } from '../tones'
import { askFound, foundIn } from './findings'
import LevelSwitch from './LevelSwitch.vue'
import RunningNow from './RunningNow.vue'
import ToAll from './ToAll.vue'

const props = defineProps<{ level: string | null; known: boolean }>()
const emit = defineEmits<{ search: []; capture: []; beside: []; other: [] }>()
const router = useRouter()
const route = useRoute()

const back = ref(false)
const forward = ref(false)
const step = () => {
  back.value = !!window.history.state?.back
  forward.value = !!window.history.state?.forward
}
step()
router.afterEach(step)

const levels = computed(() => start.value?.levels ?? [])
const go = (level: string | null) => openLevel(router, level, props.level)
useKey(() => 'global', () => go(null), { does: () => 'All levels' }) // which the name toft does too, wherever it stands

// the menu says it beside its screen, and the button of a menu that is not there says it for it
watch(() => levelNamed(props.level ?? '')?.name, (level) => {
  if (level && !foundIn.has(level)) void askFound(level)
}, { immediate: true })
const found = computed(() => (props.level ? foundIn.get(props.level) : 0))

// It is one line: what it has no room for says less, or stands behind one button (`LevelSwitch`). A button
// that does not show at all keeps its key.
const [SHORT, SHORTER, LEAST] = [1190, 700, 640] // px
const box = useTemplateRef('box')
const width = ref(Infinity) // until it is known
const look = () => { width.value = box.value?.offsetWidth || Infinity }
// in the next frame: what changes the header while it is measured is an error of the page
const sized = new ResizeObserver(() => { requestAnimationFrame(look) })
onMounted(() => {
  look()
  if (box.value) sized.observe(box.value)
})
onUnmounted(() => sized.disconnect())
const isShort = computed(() => width.value <= SHORT)
const isShorter = computed(() => width.value <= SHORTER)
const noRoom = computed(() => ({ 'no-room': width.value <= LEAST }))
</script>

<template>
  <header ref="box" :class="toneOf(level === null ? null : levelNamed(level))">
    <div class="row tight">
      <KeyButton
        v-if="narrow || folded" act="foldMenu" look="icon" class="to-menu" :label="found ? `Menu, ${found} found by Doctor` : 'Menu'"
        :aria-expanded="narrow ? drawer : undefined" data-turns-menu @press="turnMenu"
      >
        <ShapeIcon shape="menu" /><span v-if="found" class="badge">{{ found }}</span>
      </KeyButton>
      <ToAll v-if="narrow || folded" :level="level" in-header />
      <KeyButton act="back" look="icon" label="Back" :unavailable="back ? null : 'Nothing to go back to'" @press="router.back()">
        <ShapeIcon shape="back" />
      </KeyButton>
      <KeyButton act="forward" look="icon" label="Forward" :unavailable="forward ? null : 'Nothing to go forward to'" @press="router.forward()">
        <ShapeIcon shape="forward" />
      </KeyButton>
      <KeyButton act="newTab" look="icon" :class="noRoom" label="Open this page in a new tab" @press="openTab(router, placeOf(route, router))">
        <ShapeIcon shape="tab" />
      </KeyButton>
      <KeyButton act="beside" look="icon" :class="noRoom" :on="!!beside" :label="beside ? 'Close the page beside' : 'Open this page beside it too'" @press="emit('beside')">
        <ShapeIcon shape="beside" />
      </KeyButton>
      <KeyButton v-if="beside" act="otherSide" small @press="emit('other')">Other side</KeyButton>
    </div>
    <LevelSwitch :levels="levels" :level="level" :width="width" @go="go" />
    <KeyButton act="search" look="search" @press="emit('search')">
      <ShapeIcon shape="search" /><span class="grow">Search<span class="and-more"> and commands</span></span>
    </KeyButton>
    <KeyButton act="capture" anywhere :look="isShorter ? 'icon' : 'plain'" :label="isShort ? 'Capture' : undefined" :key-when="() => !capturing || !!goesOn" :unavailable="!levels.length ? 'There is no level yet. Make a tenant first' : known ? null : 'There is no such level'" @press="emit('capture')">
      <ShapeIcon shape="plus" /><template v-if="!isShorter">Capture</template>
    </KeyButton>
    <RunningNow v-if="level && known" :key="level" :level="level" :few="isShort" :fewer="isShorter" />
    <RouterLink v-else-if="!level" class="running" to="/global" aria-label="Global shows counts only"><span>{{ isShort ? 'Counts only' : 'Global shows counts only' }}</span></RouterLink>
  </header>
</template>
