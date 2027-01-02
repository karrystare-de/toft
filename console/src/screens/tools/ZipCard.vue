<script setup lang="ts">
// "On another computer", first beside a kit's form: the kit as a zip, in one of three sizes. What each
// weighs and what has to come for it stand there before one asks; then how far it is, and what is typed on
// the other computer.
import { computed, onMounted, shallowRef, useId, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import TimeOf from '../../components/TimeOf.vue'
import WarningList from '../../components/WarningList.vue'
import { copyText } from '../../copy'
import { followLost } from '../../focus'
import { notActive, pageIn } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { asLast, forgetEnded, getZip, goingIn, isOfNetwork, linesFor, nameOf, type OneSize, pick, picked, saveAgain, saysOf, type Size, SIZES, type System, SYSTEMS, toldOf, untilDay, useEnded, useZips, wantsSizes, type Which, type Zip, zipsOf } from './zips'
import ZipGoing from './ZipGoing.vue'
import ZipSteps from './ZipSteps.vue'

const props = defineProps<{ level: string; kit: string }>()
const level = () => props.level
useZips(level)
useEnded(level, () => props.kit)
const there = computed(() => zipsOf(props.level))
const sizes = shallowRef<OneSize[]>([])
usePoll<{ sizes: OneSize[] }>({
  ask: (signal) => get(inLevel(props.level, 'kits', props.kit, 'sizes'), {}, signal),
  got: (answer) => { sizes.value = answer.sizes },
  every: () => null,
  key: () => `${props.level} ${props.kit} ${there.value.turns}`,
  whenShown: true,
})

const which = computed(() => asLast(props.kit))
/** The console and its browser are on one computer, and what is offered first is for Windows. */
const isHere = /Windows/.test(navigator.userAgent)
const sizeOf = (size: Size) => sizes.value.find((one) => one.size === size && (size === 'slim' || one.system === picked.value.system))
const now = computed(() => sizeOf(which.value.size))
const weighs = ({ at_least: atLeast }: OneSize, bytes: number) => `${atLeast ? 'at least ' : ''}${humanSize(bytes)}`
/** What comes with everything, or is fetched there without it. */
const fetches = computed(() => `It fetches Python${sizes.value.some(({ parts }) => parts.some(({ part, bytes }) => part === 'wheels' && bytes !== 0)) ? ' and its packages' : ''}`)
const SAYS: Record<Size, () => string> = { slim: () => `uv has to be there. ${fetches.value}.`, box: () => `${fetches.value} at its first run.`, package: () => 'Runs with no internet.' }
const loads = computed(() => {
  if (!now.value) return ''
  const { last_day: last, size, download_bytes: bytes } = now.value
  if (last) return `toft still has it, ${untilDay(last)}`
  return bytes ? `downloads ${weighs(now.value, bytes)} first` : size === 'slim' ? 'nothing to download' : 'toft has its parts'
})

const going = computed(() => goingIn(props.level))
const mine = computed(() => (going.value?.kit === props.kit ? going.value : null))
const isMaking = computed(() => !!mine.value && mine.value.step !== 'begins')
const ended = computed(() => (isMaking.value ? undefined : there.value.ended[props.kit]))
const ready = computed(() => ended.value?.zip ?? null)
const isThere = (zip: Zip) => !there.value.zips || there.value.zips.some(({ id }) => id === zip.id)
const keeps = computed(() => {
  if (!ready.value || !isThere(ready.value)) return '' // it was deleted meanwhile
  const until = untilDay(ready.value.last_day)
  return ended.value?.isAnew ? `toft keeps it ${until}.` : `Nothing was made anew: toft still had it, ${until}.`
})
const failed = computed(() => {
  const { failure, part, ...its } = ended.value ?? { failure: null, part: null }
  if (!failure) return null
  const isMissing = isOfNetwork(failure)
  const title = failure.unsure ? 'It is not known whether the zip was made' : part && isMissing ? `No zip, as ${part} did not come` : 'No zip was made'
  return { its: its as Which & { said: string | null }, issue: { ...failure, message: `${title}: ${failure.message}` }, isProxied: isMissing && failure.code !== 'COMMAND_MISSING', other: isMissing && 'size' in its && its.size !== 'slim' }
})
const others = computed(() => (there.value.zips ?? []).filter((zip) => zip.kit === props.kit && zip.id !== ready.value?.id && (isMaking.value || zip.id !== now.value?.id)))
/** Of the kit as it is: a zip has an id of its own for each state of its files. */
const isOfNow = (zip: Zip) => !sizes.value.length || sizes.value.some(({ id }) => id === zip.id)
const told = computed(() => (mine.value && isMaking.value ? `Being made: ${saysOf(mine.value)}. ${toldOf(mine.value)}` : ready.value ? `${visible(ready.value.file)} is saved by the browser.` : ''))

const router = useRouter()
/** To this kit's page, from wherever its reader is once the zip is made. */
function open(): () => unknown {
  const page = pageIn(props.level, 'commands', `toolkit.${props.kit}`)
  return () => router.push(page)
}
const asks = (one: Which) => getZip(props.level, { kit: one.kit, size: one.size, system: one.system }, open())
/** An archived level makes none, and gives the one that is there. */
function press(): void {
  const zip = notActive(props.level) ? there.value.zips?.find(({ id }) => id === now.value?.id) : null
  void (zip ? saveAgain(props.level, zip, open()) : asks(which.value))
}
const cannot = computed(() => {
  if (which.value.size === 'slim' && there.value.alone.includes(props.kit)) return 'It is being started'
  if (which.value.size !== 'slim' && there.value.mine?.kit === props.kit) return going.value?.isMine ? 'It is being started' : 'It waits until the other zip is made'
  return now.value?.id ? null : notActive(props.level)
})
function choose(one: { size?: Size; system?: System }): void {
  forgetEnded(props.level, props.kit)
  pick(one)
}
const copy = async () => { if (ready.value && await attempt(() => copyText(linesFor(ready.value as Zip), 'the lines'))) tell('Copied what to type there.', { hint: 'Type it in the folder that the zip is in.' }) }

/** What a browser calls a second file of that name. */
const secondOf = (file: string) => file.replace(/(\.\w+)$/, ' (1)$1')
const box = useTemplateRef('box')
const group = useId()
// what had the focus goes as the card shows the next thing
followLost(() => [isMaking.value, ended.value, others.value], () => box.value?.querySelector<HTMLElement>(isMaking.value ? '[data-zip=stop]' : failed.value ? '[data-zip=again]' : ready.value ? 'pre' : '[data-zip=get]'))
onMounted(() => { // the form, which is there by then, would have it else
  if (!wantsSizes(props.level, props.kit)) return
  const size = box.value?.querySelector<HTMLInputElement>('input:checked')
  size?.focus({ preventScroll: true })
  size?.scrollIntoView?.({ block: 'center' })
})
</script>

<template>
  <section ref="box" class="card zip-card" aria-label="On another computer">
    <h2>On another computer</h2>
    <p class="hidden" role="status">{{ told }}</p>
    <div v-if="ready" class="stack zip-ready">
      <p class="note"><b>{{ visible(ready.file) }}</b> is saved by the browser, {{ humanSize(ready.bytes) }}. {{ keeps }}</p>
      <WarningList :warnings="ended?.warnings ?? []" />
      <b class="small">There</b>
      <pre class="zip-there" role="group" tabindex="0" aria-label="What to type there">{{ visible(linesFor(ready)) }}</pre>
      <div class="row"><KeyButton act="copyText" small @press="copy">Copy these lines</KeyButton></div>
      <p class="muted small">If that folder had one of this name already, the browser called this one <code>{{ visible(secondOf(ready.file)) }}</code>: type that name, in quotes.</p>
      <p class="muted small">Its settings are in <code>.env</code>, with names and no values: no password of toft goes along.</p>
    </div>
    <ZipSteps v-if="mine && isMaking" :level="level()" :going="mine" />
    <div v-else class="stack">
      <div class="zip-sizes" role="radiogroup" aria-label="What the zip holds">
        <label v-for="{ size, name } in SIZES" :key="size" class="zip-pick" :class="{ 'is-on': size === which.size }">
          <input type="radio" :name="group" :value="size" :checked="size === which.size" @change="choose({ size })">
          <span class="grow">
            <span class="zip-size"><b>{{ name }}</b><span v-if="sizeOf(size)" class="muted small">{{ weighs(sizeOf(size) as OneSize, sizeOf(size)?.bytes ?? 0) }}</span></span>
            <span class="muted small">{{ SAYS[size]() }}</span>
          </span>
        </label>
      </div>
      <div class="row">
        <span class="muted small">For</span>
        <span v-if="which.size === 'slim'" class="small">Linux and Windows alike</span>
        <template v-else>
          <span class="segments" role="group" aria-label="For which computer">
            <KeyButton v-for="{ system, name } in SYSTEMS" :key="system" alike small look="segment" :current="system === picked.system" @press="choose({ system })">{{ name }}</KeyButton>
          </span>
          <span v-if="picked.isFirst && isHere" class="muted small">as this computer</span>
        </template>
      </div>
      <OwnKeys v-if="failed">
        <ErrorBox :issue="failed.issue">
          <details v-if="failed.its.said"><summary>What it said</summary><pre class="zip-there">{{ visible(failed.its.said) }}</pre></details>
          <div class="row">
            <KeyButton act="tryAgain" small data-zip="again" @press="asks(failed.its)">Try again</KeyButton>
            <KeyButton v-if="failed.other" alike small @press="asks({ kit, size: 'slim', system: null })">The tool alone, no download</KeyButton>
          </div>
          <p v-if="failed.isProxied" class="muted small">Behind a proxy: HTTPS_PROXY has to be set where the console was started.</p>
        </ErrorBox>
      </OwnKeys>
      <div class="row">
        <KeyButton act="getZip" data-zip="get" :look="ready || failed ? 'plain' : 'main'" :unavailable="cannot" @press="press">{{ now?.id ? 'Save it again' : 'Get as zip' }}</KeyButton>
        <span class="muted small grow">{{ loads }}</span>
      </div>
    </div>
    <ZipGoing v-if="going && !mine" :level="level()" :going="going" />
    <div v-if="others.length" class="zip-others">
      <span class="muted small">toft still has</span>
      <ul>
        <li v-for="zip in others" :key="zip.id">
          <span class="grow">{{ nameOf(zip) }}<br><span class="muted small">{{ humanSize(zip.bytes) }}, made <TimeOf :at="zip.made_at" />{{ isOfNow(zip) ? '' : ', before the kit changed' }}, {{ untilDay(zip.last_day) }}</span></span>
          <KeyButton alike small @press="saveAgain(level(), zip, open())">Save again<span class="hidden">: {{ nameOf(zip) }}</span></KeyButton>
        </li>
      </ul>
    </div>
  </section>
</template>
