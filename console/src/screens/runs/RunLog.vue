<script setup lang="ts">
// A run's log: what it wrote to stderr. A running job's is followed as it grows; a long one is
// read back a part at a time, and found in as a whole: the server looks.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { failureOf, get, inLevel, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import GridFind from '../../components/GridFind.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import MarkedText from '../../components/MarkedText.vue'
import { copyText } from '../../copy'
import { usePartKeys } from '../../keys'
import { pageIn } from '../../levels'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { appended, around, earlier, endsAt, type Held, litIn, startOf, startsAt, textOf } from './log'
import { type Found, useLogFind } from './logfinding'
import type { Log } from './shapes'

const props = defineProps<{
  level: string; runId: string; running: boolean
  /** A run that ended without a line takes one line here too. */
  brief?: boolean
}>()
const address = computed(() => inLevel(props.level, 'runs', props.runId, 'log'))

const held = shallowRef<Held>([])
const last = shallowRef<Log | null>(null) // the newest answer, for all but its text
const follow = ref(true)
const size = computed(() => last.value?.size ?? 0)
const live = computed(() => !!last.value?.live)
/** Where what can still be read begins: a call in main keeps the end of a long log only. */
const first = computed(() => last.value?.first ?? 0)
/** Whether the page holds the log's end; it does not once a reader went far back. */
const atEnd = computed(() => endsAt(held.value) >= size.value)

let from: number | null = null // where the log goes on that was asked for; null: its end
const { now } = usePoll<Log>({
  ask: (signal) => {
    from = live.value && held.value.length ? endsAt(held.value) : null
    return get(address.value, { after: from }, signal)
  },
  got: (part) => {
    const followed = from !== null
    last.value = part
    if (followed && !part.live) {
      // what is kept once a job ends is another text, redacted and cut: read its end anew
      void now().then(() => { if (!follow.value) again() }) // to the line that was found, in that text
      return
    }
    if (followed && from !== endsAt(held.value)) return // the reader went elsewhere meanwhile
    if (!followed) held.value = part.log === null ? [] : startOf(part)
    else if (part.log !== null) held.value = appended(held.value, part)
    if (follow.value) void toBottom()
  },
  every: () => (follow.value && (live.value || props.running) ? 1000 : null),
})
watch(() => props.running, () => void now())
watch(follow, (on) => { if (on) void newest() })

const box = useTemplateRef('box')
async function toBottom(): Promise<void> {
  await nextTick()
  if (box.value) box.value.scrollTop = box.value.scrollHeight
}
async function newest(): Promise<void> {
  if (!atEnd.value) held.value = []
  await now()
  await toBottom()
}

const earlierFailed = shallowRef<Issue | null>(null)
async function goBack(): Promise<void> {
  follow.value = false
  const from = startsAt(held.value)
  try {
    const part = await get<Log>(address.value, { before: from })
    if (startsAt(held.value) !== from || part.log === null) return
    const before = box.value?.scrollHeight ?? 0
    held.value = earlier(held.value, part)
    earlierFailed.value = null
    await nextTick() // keep the line that was read where it was
    if (box.value) box.value.scrollTop += box.value.scrollHeight - before
  } catch (error) {
    earlierFailed.value = failureOf(error)
  }
}

// -- finding in it
const part = useTemplateRef('part')
const bar = useTemplateRef('bar')
/** Go to the line that was found: the part before it and the one that begins with it, unless that shows. */
async function show({ at }: Found, signal: AbortSignal): Promise<void> {
  follow.value = false
  if (!held.value.some(({ start }) => start === at)) {
    const [before, after] = await Promise.all([
      at > first.value ? get<Log>(address.value, { before: at }, signal) : null, get<Log>(address.value, { after: at }, signal),
    ])
    signal.throwIfAborted()
    held.value = around(before, after)
    last.value = after
  }
}
const { wanted, words, hit, failed, said: sayFound, begin, step, stop, again } = useLogFind({ address: () => `${address.value}/find`, show })
const parts = computed(() => held.value.map(({ text, start }) => ({ text, start, lit: start === hit.value?.at ? litIn(text, words.value) : null })))
watch([hit, words], async () => {
  await nextTick()
  const [log, line] = [box.value, box.value?.querySelector('mark') ?? box.value?.querySelector('.log-hit')]
  if (log && line) log.scrollTop += line.getBoundingClientRect().top - log.getBoundingClientRect().top - log.clientHeight / 3
})
function find(): void {
  if (wanted.value === null) begin()
  else bar.value?.start()
}
function leave(): void {
  stop()
  box.value?.focus({ preventScroll: true })
}
function keyed(event: KeyboardEvent): void {
  if (event.altKey || event.metaKey || event.shiftKey) return
  const run = event.ctrlKey ? (event.key.toLowerCase() === 'f' && held.value.length ? find : undefined)
    : event.key === 'Escape' && wanted.value !== null ? leave : undefined
  if (!run) return
  event.preventDefault()
  event.stopPropagation()
  run()
}
usePartKeys({
  name: 'In the log', at: () => part.value, later: 'Tab goes into the log, and there Ctrl+F, Find looks through the whole of it.',
  lines: () => (bar.value?.has(document.activeElement)
    ? [['Next', 'Enter'], ['Previous', 'Shift+Enter'], ['Close', 'Escape'], ['Find', 'Ctrl+F']]
    : [['Read on', 'ArrowUp | ArrowDown | PageUp | PageDown | Home | End'], ['Find in the whole log', 'Ctrl+F'], ...(wanted.value === null ? [] : [['Close the find field', 'Escape']] as const)]),
})

const copied = ref(false)
async function copy(): Promise<void> {
  const text = visible(textOf(held.value))
  copied.value = await attempt(() => copyText(text, 'the log'))
}
watch(held, () => { copied.value = false })

const said = computed(() => {
  if (!last.value) return ''
  if (live.value) return follow.value ? 'live: new lines show as they are written' : 'paused: the run goes on'
  return held.value.length ? visible(last.value.note ?? '') : '' // without a log, it shows below
})
</script>

<template>
  <p v-if="brief && !running && last && !held.length" class="muted small">Its log: {{ visible(last.note ?? 'it wrote nothing') }}.</p>
  <section v-else class="card log-card" aria-label="Log">
    <div class="log-head">
      <h2>Log</h2>
      <span class="muted small grow">{{ said }}</span>
      <KeyButton v-if="running" act="follow" small :on="follow" @press="follow = !follow">
        <span class="dot" :class="{ on: follow }" />{{ follow ? 'Following' : 'Follow' }}
      </KeyButton>
      <KeyButton v-if="startsAt(held) > first" act="earlier" small @press="goBack">Earlier</KeyButton>
      <KeyButton v-if="!atEnd && !follow" act="newest" small @press="newest">Newest</KeyButton>
      <KeyButton alike small :unavailable="held.length ? null : 'There is nothing to find in'" @press="find">Find <KeyHint keys="Ctrl+F" /></KeyButton>
      <KeyButton act="copyText" small :unavailable="held.length ? null : 'There is nothing to copy'" @press="copy">
        {{ copied ? 'Copied' : 'Copy' }}
      </KeyButton>
    </div>
    <ErrorBox v-if="earlierFailed" :issue="earlierFailed" />
    <div ref="part" @keydown="keyed">
      <GridFind v-if="wanted !== null" ref="bar" v-model="wanted" class="log-find" label="Find in the log" example="Words of a line, any order" :said="sayFound" @step="step" @close="leave" />
      <ErrorBox v-if="failed" :issue="failed" />
      <div ref="box" class="log" role="log" aria-live="off" aria-label="Run log" tabindex="0">
        <div v-if="startsAt(held) > first" class="log-note">There is more before this.</div>
        <div v-else-if="startsAt(held) > 0" class="log-note">What it wrote before this is no longer held.</div>
        <pre v-for="{ text, start, lit } in parts" :key="start" v-memo="[text, lit]"><template v-if="lit"><span class="log-hit"><MarkedText :pieces="lit.line" /></span>{{ visible(lit.rest) }}</template><template v-else>{{ visible(text) }}</template></pre>
        <div v-if="last && !held.length" class="log-note">
          {{ visible(last.note ?? 'It wrote nothing yet.') }}
          <RouterLink v-if="last.kept_in" :to="pageIn(level, 'runs', last.kept_in)">Open that run</RouterLink>
        </div>
      </div>
    </div>
    <p class="muted small log-foot">
      What the call wrote to stderr: redacted before it is kept, its end kept when it is long, and
      pruned after 30 days while the run stays.
    </p>
  </section>
</template>
