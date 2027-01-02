<script setup lang="ts">
// The page beside the page: any page of the same level, with a history, a title and keys of its
// own. The page's address is the other one's, so a reload leaves this one out. In a narrow window it is over
// the page, or under it: `shows` says which, and is undefined where both show.
import { computed, onBeforeUnmount, provide, ref, shallowReactive, shallowRef, useTemplateRef, watch } from 'vue'
import {
  routeLocationKey, type RouteLocationNormalizedLoaded, type RouteLocationRaw, routerKey, RouterView, routerViewLocationKey, useRouter,
} from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { followFocus } from '../focus'
import { broken } from '../opened'
import { type Place, placeOf } from '../looking'
import { besideRouter } from '../router'
import { useRecent } from '../recent'
import { beside, levelOf } from '../tabs'
import { visible } from '../text'
import { TITLE } from '../title'
import { VISIT, type Visit } from '../visits'
import AsLeft from './AsLeft.vue'
import PageKeys from './PageKeys.vue'

const props = withDefaults(defineProps<{ to: { place: Place }; shows?: boolean }>(), { shows: undefined })
const main = useRouter()
const router = besideRouter()
const { history } = router.options
const box = useTemplateRef('box')
const here = () => props.shows ?? !!box.value?.contains(document.activeElement)

// steps back there are: the history in memory doesn't tell
const steps = ref(0)
const push = history.push.bind(history)
history.push = (to, state) => {
  steps.value += 1
  push(to, state)
}
function back(): void {
  steps.value -= 1
  history.go(-1)
}

const title = ref<string | null>(null)
const visit = shallowRef<Visit>(new Map())
const visits = new WeakMap<object, Visit>() // by the step of the history it is
provide(TITLE, title)
useRecent(router, title)
provide(VISIT, visit)
let asked: RouteLocationRaw = '' // where a link here leads, with what it looks for
const go = router.push
router.push = (to) => go((asked = to))
router.beforeEach((to) => {
  if (levelOf(to) === beside.value?.level) return true
  void main.push(asked) // another level's page is not for here
  return false
})
router.afterEach((_to, _from, failure) => {
  if (failure) return
  broken.value = null
  visit.value = visits.get(history.state) ?? new Map()
  visits.set(history.state, visit.value)
  if (box.value) box.value.scrollTop = 0
})
followFocus(router, () => box.value, () => visit.value) // the router goes with this side

// what `app.use(router)` gives the page, for what is in here
const route = router.currentRoute
const read = Object.fromEntries(Object.keys(route.value).map((key) => [
  key, { enumerable: true, get: () => route.value[key as keyof RouteLocationNormalizedLoaded] },
]))
provide(routerKey, router)
provide(routeLocationKey, shallowReactive(Object.defineProperties({}, read)) as RouteLocationNormalizedLoaded)
provide(routerViewLocationKey, route)

const ready = ref(false)
watch(() => props.to, async ({ place }) => {
  await router.push(place)
  ready.value = true
}, { immediate: true })
onBeforeUnmount(() => history.destroy())

const name = computed(() => visible(title.value ?? String(route.value.meta.title ?? '')))
function swap(): void {
  const there = placeOf(main.currentRoute.value, main)
  const mine = placeOf(route.value, router)
  void main.push(mine)
  void router.push(there)
}
const level = computed(() => beside.value?.level ?? null)
const page = useTemplateRef('page')
defineExpose({ focus: (how?: FocusOptions) => box.value?.focus(how), toLast: () => !!page.value?.toLast(), here, name, pane: () => box.value, steps: () => steps.value, back })
</script>

<template>
  <section ref="box" class="beside-page" tabindex="-1" :inert="shows === false" :aria-label="`Beside: ${name}`">
    <PageKeys :here="here" :level="level" bar>
      <div class="beside-bar">
        <KeyButton act="back" look="icon" small label="Back, on this side" :unavailable="steps ? null : 'Nothing to go back to'" @press="back">
          <ShapeIcon shape="back" />
        </KeyButton>
        <b class="grow">{{ name }}</b>
        <KeyButton alike small @press="swap">Swap sides</KeyButton>
        <KeyButton alike look="icon" small label="Close this side" @press="beside = null"><ShapeIcon shape="close" /></KeyButton>
      </div>
    </PageKeys>
    <PageKeys ref="page" :here="here" :level="level" :pane="() => box">
      <template v-if="ready"><AsLeft /><RouterView :key="route.path" /></template>
    </PageKeys>
  </section>
</template>
