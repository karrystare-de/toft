<script setup lang="ts">
// G, then the letter of a screen or the number of a pin. Who knows it never sees the list, which comes after a
// third of a second. The focus stays where it is until a page opens.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ACTS } from '../acts'
import { screenIn } from '../goto'
import { isBusy, shownKeys, useKey } from '../keys'
import type { Place } from '../looking'
import { onTop } from '../modal'
import { NAMES_NOTHING, tell } from '../notices'
import { usePinning } from '../pinning'
import { useQuicks, wayTo } from '../quicks'
import { number } from '../text'
import GoList from './GoList.vue'
import { GO_TO, going, waitForLetter } from './going'

const props = defineProps<{ level: string | null }>()
const emit = defineEmits<{ open: [place: Place] }>()
const PAUSE = 350 // ms from G to the list

const router = useRouter()
const quicks = useQuicks(() => props.level)
const { openGone } = usePinning(() => props.level)
function toPin(place: number): void {
  const { pins } = quicks.value ?? {}
  const one = pins?.[place - 1]
  if (!pins) tell('It is not known yet what is pinned here.')
  else if (!one) tell(!pins.length ? `Nothing is pinned here yet. ${shownKeys(ACTS.pin).join('+')} pins this page.` : pins.length === 1 ? 'Only one is pinned here.' : `Only ${number(pins.length)} are pinned here.`, { on: NAMES_NOTHING })
  else if (one.gone) openGone(one, router)
  else emit('open', wayTo(props.level ?? '', one))
}

const listed = ref(false)
let pause: number | undefined
let stop = () => {}
function start(): void {
  stop = waitForLetter((screen) => emit('open', screenIn(props.level, screen)), props.level === null ? null : toPin)
  pause = window.setTimeout(() => { listed.value = true }, PAUSE)
}
useKey(() => 'goTo', start, { enabled: () => !isBusy(), does: () => GO_TO })

// a click elsewhere, another window, another page and a box over this one end it, as Esc does
const elsewhere = ({ target }: Event) => { if (!(target instanceof Element && target.closest('.go-panel'))) stop() }
const away = () => stop()
watch(going, (now, before) => {
  if (now) listed.value = true // the first of two letters
  if (now !== null && before !== null) return
  const how = now === null ? 'removeEventListener' : 'addEventListener'
  window[how]('pointerdown', elsewhere, true)
  window[how]('blur', away)
  if (now !== null) return
  clearTimeout(pause)
  listed.value = false
}, { flush: 'sync' })
const route = useRoute()
watch([() => route.fullPath, onTop], away)
onBeforeUnmount(away)

const FIRSTS: Record<string, string> = { D: 'the Design space, and Data’s Sources and Dictionaries', S: 'Safety and admin' }
const said = computed(() => (!listed.value ? '' : going.value ? `G ${going.value}: now the second letter.` : `Go to a screen: now its letter${props.level === null ? '' : ', or the number of a pin'}. F1 has them all.`))
</script>

<template>
  <span class="hidden go-said" role="status">{{ said }}</span>
  <section v-if="listed && going !== null" class="go-panel" aria-label="Go to a screen">
    <div class="row">
      <b>{{ going ? `G ${going} …` : 'G …' }}</b>
      <span class="muted grow">{{ going ? `now the second letter: ${FIRSTS[going] ?? ''}` : `now the letter of a screen${level === null ? '' : ', or the number of a pin'}` }}</span>
      <span class="muted"><span class="keys"><kbd>Esc</kbd></span> stops</span>
    </div>
    <GoList :level="level" :first="going" @go="stop" />
  </section>
</template>
