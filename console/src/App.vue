<script setup lang="ts">
import { computed, nextTick, onUnmounted, provide, ref, useTemplateRef, watch, watchEffect, watchPostEffect } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { aboutIn } from './about'
import EmptyState from './components/EmptyState.vue'
import NoticeBar from './components/NoticeBar.vue'
import { useKeeping } from './asleft'
import { keptIn } from './begins'
import { guardDrops } from './drops'
import { followFocus, followLost } from './focus'
import { goingOn, useFollowing } from './following'
import { pressNow, pressSoon, type Wanted } from './keys'
import { meant } from './letters'
import { onceLeft } from './modal'
import { firstLevel, labelOf, levelNamed, loadStart, notActive, pageIn, start } from './levels'
import { withLook } from './look'
import { type Place, placeOf } from './looking'
import { drawer, folded, narrow } from './menu'
import { NAMES_NOTHING, show, tell } from './notices'
import { useOneLines } from './onelines'
import { useOtherTabs } from './othertabs'
import { useLists } from './pages'
import { naming } from './pinning'
import { usePoll } from './poll'
import { ELSEWHERE } from './rows'
import { FIRST } from './screens'
import { useRecent } from './recent'
import CaptureBox from './screens/inbox/CaptureBox.vue'
import { boxOf, capturing, type Capturing, goesOn, readTyped } from './screens/inbox/capturing'
import { labs } from './screens/notebooks/frames'
import { LabFrames } from './screens/notebooks/load'
import { keepsLeft, LEFT } from './screens/search/left'
import { notSaved } from './screens/tools/zips'
import AsLeft from './shell/AsLeft.vue'
import GoTo from './shell/GoTo.vue'
import KeysHelp from './shell/KeysHelp.vue'
import LeftOut from './shell/LeftOut.vue'
import MenuDrawer from './shell/MenuDrawer.vue'
import NoLevel from './shell/NoLevel.vue'
import NotAnswered from './shell/NotAnswered.vue'
import PinName from './shell/PinName.vue'
import OlderPage from './shell/OlderPage.vue'
import PageKeys from './shell/PageKeys.vue'
import SearchPalette from './shell/SearchPalette.vue'
import SideNav from './shell/SideNav.vue'
import SidePane from './shell/SidePane.vue'
import TabStrip from './shell/TabStrip.vue'
import TopBar from './shell/TopBar.vue'
import { beside, current, forgetTabs, nameTab, openTab } from './tabs'
import { visible } from './text'
import { followClock } from './time'
import { useTips } from './tips'
import { title } from './title'
import { showIcon } from './tones'
import { present } from './visits'
import { useWorked } from './worked'

const route = useRoute()
const router = useRouter()
const main = useTemplateRef('main')
const mainRows = useTemplateRef('mainRows')
const side = useTemplateRef('side')
const help = useTemplateRef('help')
provide(LEFT, keepsLeft())
guardDrops()
useOneLines()
useTips()
useKeeping()
useRecent(router, title)
const inGlobal = computed(() => route.path.startsWith('/global'))
/** The level this page is in; null in Global. */
const level = computed(() => {
  if (inGlobal.value) return null
  const named = route.params.level
  return typeof named === 'string' ? named : start.value && firstLevel(start.value)
})
const known = computed(
  () => inGlobal.value || !route.params.level || !!start.value?.levels.some((l) => l.name === level.value),
)

/** There is none to open yet, or the form of the first one is still open. */
const making = ref(false)
const none = computed(() => !!start.value && (making.value || !start.value.levels.length))

// tenants come and go while the console runs
const levels = usePoll({
  ask: withLook(loadStart),
  got: (answer) => {
    if (!start.value && answer.address?.said) show({ text: answer.address.said, stays: true, on: NAMES_NOTHING })
    start.value = answer
  },
  every: () => 30_000,
})
useOtherTabs(levels.now)
const inIt = () => (start.value && known.value ? level.value : null)
useWorked(inIt, () => route.fullPath)
useLists(inIt)

useFollowing(() => level.value, (of, ...path) => router.push(pageIn(of, ...path)), notSaved)
const shownName = () => title.value ?? (route.meta.title as string | undefined)
watchEffect(() => {
  const of = shownName()
  if (of) nameTab(visible(of))
  document.title = [goingOn(level.value), of, level.value && labelOf(level.value), 'toft']
    .filter((part) => typeof part === 'string').map((part) => visible(part)).join(' · ')
})
watchEffect(() => showIcon(inGlobal.value ? null : levelNamed(level.value ?? '')))
// the header stays, as high as its buttons need: the page beside is in sight under it, and so is a row
// that is walked to
const sized = new ResizeObserver(([header]) => {
  document.documentElement.style.setProperty('--header', `${Math.ceil(header?.borderBoxSize[0]?.blockSize ?? 0)}px`)
})
watchPostEffect(() => {
  const header = start.value && document.querySelector('header')
  if (header) sized.observe(header)
})
onUnmounted(() => sized.disconnect())
onUnmounted(forgetTabs)
onUnmounted(followClock())
onUnmounted(followFocus(router, () => main.value, () => present.value))

// two pages side by side, and in a narrow window the one over the other
const inSide = () => !!side.value?.here()
/** Whether the one beside is over the page, where only one of them fits. */
const isOver = ref(false)
watch(narrow, () => { isOver.value = inSide() }, { flush: 'sync' }) // as the focus is now
/** Whether that one shows; undefined where both do. */
const sideShows = computed(() => (narrow.value && beside.value ? isOver.value : undefined))
async function openBeside(place: Place): Promise<void> {
  const isThere = inSide() // its page is left by the link that has the focus, and gives it on by itself
  beside.value = { level: level.value, place }
  isOver.value = true
  await nextTick()
  if (!isThere) side.value?.focus({ preventScroll: true })
}
/** Go to the page, or to the one beside it: to the row it was left at, which it scrolls to when that is
 * out of sight, else to its start, where it scrolls nothing. */
async function toOther(aside: boolean): Promise<void> {
  isOver.value = aside
  if (sideShows.value !== undefined) await nextTick() // nothing under the other one takes the focus
  if (!(aside ? side : mainRows).value?.toLast()) (aside ? side : main).value?.focus({ preventScroll: true })
}
const turnsMenu = '[data-turns-menu]' // the button in the menu, and the one of the header while that is not there
followLost(() => folded.value || narrow.value, (had) => (had.matches(turnsMenu) && document.querySelector<HTMLElement>(turnsMenu)) || main.value)
followLost(none, () => main.value) // the first tenant's day opened
watch(() => route.path, () => { if (sideShows.value) void toOther(false) }) // what the menu or Back opened is under it
followLost(beside, () => ({ focus: () => void toOther(false) })) // the side was closed by its own button
function toggleBeside(): void {
  if (!beside.value) return void openPicked(placeOf(route, router), 'beside')
  if (inSide()) void toOther(false)
  beside.value = null
}

// Ctrl+K
const searching = ref(false)
let fromSide = false
async function search(): Promise<void> {
  if (drawer.value) {
    drawer.value = false
    await nextTick() // the page has the focus again, and its keys
  }
  fromSide = inSide()
  searching.value = true
}
watch(() => route.fullPath, () => { searching.value = false })
/** The keys of what was open before Ctrl+K, which has the focus again. */
async function showKeys(): Promise<void> {
  searching.value = false
  await nextTick()
  help.value?.toggle()
}
/** Leads back to where the reader is now, on this side: from the page that is opened next, not from one after
 * it. False when it did not. */
function wayBack(aside: boolean): () => boolean {
  const step = (): number => (aside ? side.value?.steps() : window.history.state?.position) ?? 0
  const from = step()
  return () => {
    const isNext = step() === from + 1
    if (isNext) (aside ? side.value : router)?.back()
    return isNext
  }
}
/** Open what was picked: where the reader is, in a new tab, or beside. The focus goes with it. `press`: the
 * button to press there, which is no way to go when the page here has it. */
async function openPicked(place: Place, where: 'here' | 'tab' | 'beside', press?: Wanted): Promise<void> {
  searching.value = drawer.value = false
  meant() // Enter in the list picked it
  if (press) await nextTick() // the box is gone, and the page has the focus again
  if (press && where === 'here' && pressNow(press)) return
  const back = where === 'here' ? wayBack(fromSide) : () => false // who asked for a page beside, or a tab, has it
  const { params, meta } = router.resolve(place)
  const isThere = press && pressSoon(press, (isLast) => onceLeft(isLast, () => {
    const kept = back() && keptIn(press, String(params.level), String(meta.title))
    if (kept) tell(kept.text, { hint: kept.hint, on: NAMES_NOTHING })
  }))
  try {
    if ((where === 'beside' && !narrow.value) || (where === 'here' && fromSide)) return await openBeside(place)
    if (where !== 'here') await openTab(router, place)
    else await router.push(place)
    await nextTick()
    if (!main.value?.contains(document.activeElement)) main.value?.focus({ preventScroll: true }) // a page may take the focus itself
    if (where === 'beside') tell('Two pages do not fit beside each other here.', { hint: 'Under 1,000 px it opens in a tab.' })
  } finally {
    isThere?.()
  }
}
/** Do what the page can, or begin a note over it: it has the focus again as it had before Ctrl+K. */
async function doHere(does: () => void): Promise<void> {
  searching.value = false
  meant()
  await nextTick()
  does()
}

// Ctrl+Shift+Space, whatever is open: it goes to the level of the page with the focus, and Global
// holds nothing of its own
function capture(): void {
  const of = inSide() ? beside.value?.level ?? null : level.value
  const to = of ?? 'personal'
  const why = notActive(to)
  if (why) return tell(`${why}.`, { hint: 'Open another level, and capture it there.', on: NAMES_NOTHING })
  const next: Capturing = { level: to, fromGlobal: of === null, about: aboutIn(inSide() ? side.value?.pane() : main.value) }
  if (capturing.value && boxOf(capturing.value) === boxOf(next)) goesOn.value?.() // while the last one is being kept there
  else capturing.value = next
}
watch(() => (known.value && start.value?.levels.length ? level.value ?? 'personal' : null), (of) => {
  if (of && !notActive(of)) void readTyped({ level: of })
}, { immediate: true })
provide(ELSEWHERE, (place, where) => void openPicked(place, where))
</script>

<template>
  <a class="skip" href="#main" :inert="drawer || undefined" @click.prevent="(sideShows ? side : main)?.focus()">Skip to the page</a>
  <SideNav v-if="!folded && !narrow" :level="level" />
  <MenuDrawer v-else-if="drawer" :level="level" :page="() => main" />
  <div class="beside" :inert="drawer || undefined">
    <TopBar
      v-if="start" :level="level" :known="known" @search="search" @capture="capture" @beside="toggleBeside"
      @other="toOther(!inSide())"
    />
    <TabStrip />
    <div class="panes">
    <main id="main" ref="main" tabindex="-1" :inert="sideShows">
      <OlderPage />
      <NotAnswered />
      <LeftOut />
      <template v-if="start">
        <PageKeys v-if="none || known" ref="mainRows" :level="level" :here="() => !inSide() && !drawer" :pane="() => main">
          <AsLeft />
          <NoLevel v-if="none" v-model:open="making" />
          <!-- made anew for each tab, level and page, so nothing of one stays for another -->
          <RouterView v-else :key="`${current?.id} ${route.path}`" />
        </PageKeys>
        <section v-else class="page">
          <EmptyState :title="`There is no level ${visible(level ?? '')}`">
            <span>It may have been removed. Open one of these, or make a tenant under <RouterLink :to="pageIn(start.levels[0]?.name ?? '', 'tenants')">Tenants and settings</RouterLink>:</span>
            <span class="row">
              <RouterLink v-for="one in start.levels" :key="one.name" :to="pageIn(one.name, FIRST.path)">
                {{ visible(labelOf(one.name)) }}
              </RouterLink>
            </span>
          </EmptyState>
        </section>
      </template>
    </main>
    <SidePane v-if="start && !none && known && beside" ref="side" :key="beside.level ?? ''" :to="beside" :shows="sideShows" />
    </div>
  </div>
  <LabFrames v-if="labs.size" :inert="drawer || undefined" />
  <SearchPalette v-if="searching && start" :level="known ? level : null" :aside="fromSide" @close="searching = false" @keys="showKeys" @do="doHere" @open="openPicked" />
  <GoTo v-if="start" :level="level" @open="(place) => { fromSide = inSide(); void openPicked(place, 'here') }" />
  <KeysHelp ref="help" :level="level" :of="() => (inSide() ? side?.name : visible(shownName() ?? '')) || 'This page'" />
  <CaptureBox v-if="capturing" :key="boxOf(capturing)" :to="capturing" />
  <PinName v-if="naming" :key="`${naming.level} ${naming.page}`" v-bind="naming" @cancel="naming = null" />
  <NoticeBar :level="known ? level : null" />
  <!-- of which every field is, so that the browser keeps nothing typed in one: tests/fields.test.ts -->
  <form id="nowhere" hidden novalidate autocomplete="off" @submit.prevent />
</template>
