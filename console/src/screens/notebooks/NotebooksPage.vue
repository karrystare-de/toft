<script setup lang="ts">
// Screen 25: a level's JupyterLab in the page. Opening it starts one when none runs, but for one
// that was stopped, unless a page has made a notebook to open in it. JupyterLab is drawn over the place that is kept for it here (`frames.ts`), so that leaving this screen leaves
// its notebooks as they are.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { HANDED } from '../../acts'
import { type Failure, failureOf, get, inLevel, isAwayNow } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import PageTitle from '../../components/PageTitle.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { followLost } from '../../focus'
import { usePartKeys } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { awayFrom, NAMES_NOTHING, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { make } from '../search/started'
import { enter, follow, labs, places, saveAll, wanted } from './frames'
import NotebookJobs from './NotebookJobs.vue'
import type { Server, State } from './shapes'
import { opening } from './starting'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const archived = computed(() => notActive(props.level))
const lab = computed(() => labs.get(props.level))
const names = (some: readonly string[]) => some.map(visible).join(', ')

// -- whether it runs

/** Undefined until the first answer. */
const server = shallowRef<Server | null>()
const missing = shallowRef<Failure | null>(null) // JupyterLab is not installed
const refused = shallowRef<Failure | null>(null) // why the last thing that was asked for was not done
/** The notebook that was made for its reader, until JupyterLab has it. */
const wants = computed(() => wanted.get(props.level))
const starting = computed(() => opening.has(props.level))
const { now: ask, failure } = usePoll<State & { missing: Failure | null }>({
  ask: async (signal) => {
    try {
      return { ...await get<State>(inLevel(props.level, 'notebooks'), {}, signal), missing: null }
    } catch (error) {
      const failure = failureOf(error)
      if (failure.code !== 'NOT_INSTALLED') throw error
      return { server: null, stopped: false, console: '', missing: failure }
    }
  },
  got: (answer) => {
    const first = server.value === undefined
    server.value = answer.server
    missing.value = answer.missing
    follow(props.level, answer.server, answer.console)
    if (first && !answer.server && (!answer.stopped || wants.value) && !answer.missing && !archived.value) void begin()
  },
  every: () => 5000,
})

/** What is not saved, and can't be: the console is gone, and JupyterLab's page has no other way. */
const kept = computed(() => (isAwayNow(failure.value) || lab.value?.isCut ? (lab.value?.unsaved ?? []) : []))

async function begin(): Promise<void> {
  refused.value = null
  try {
    await opening.start(props.level)
  } catch (error) {
    refused.value = failureOf(error)
  }
  await ask()
}

// -- the end of it

const asking = shallowRef<{ first: boolean; unsaved: string[] } | null>(null)
const stopping = ref(false)
function askToStop(): void {
  asking.value = { first: true, unsaved: lab.value?.unsaved ?? [] }
}
/** Save what is not saved, then stop it. What can't be saved is lost only when that was said too. */
async function stop(): Promise<void> {
  const loses = asking.value?.first === false
  asking.value = null
  refused.value = null
  stopping.value = true
  try {
    const left = loses ? [] : await saveAll(props.level)
    if (left.length) {
      asking.value = { first: false, unsaved: left }
      return
    }
    const { report } = await make(props.level, 'notebook.stop', {})
    labs.delete(props.level)
    server.value = null
    const note = report?.note
    tell(`Stopped JupyterLab for ${name.value}.`, { hint: typeof note === 'string' ? visible(note) : null, on: awayFrom(props.level, 'JupyterLab was stopped.') })
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    stopping.value = false
  }
  await ask()
}

// -- VS Code

const inCode = ref(false)
async function openInCode(): Promise<void> {
  refused.value = null
  inCode.value = true
  try {
    const { warnings } = await make(props.level, 'notebook.open', { vscode: true })
    tell(`${name.value}’s notebooks scope opens in VS Code.`, { hint: 'Its kernel is main’s Python.', warnings, on: NAMES_NOTHING })
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    inCode.value = false
  }
}
const noCode = computed(() => archived.value ?? (inCode.value ? 'VS Code is being opened' : null))

// -- the focus: Stop and Start go with what they did

const heading = useTemplateRef('heading')
followLost(() => [server.value, starting.value, lab.value, missing.value], () => heading.value)

// -- the place for it

const place = useTemplateRef('place')
const jobs = useTemplateRef('jobs')
/** Of two pages side by side, one has it. */
const here = computed(() => !!place.value && places.get(props.level)?.box === place.value)
const taken = computed(() => places.has(props.level) && !here.value)
function take(): void {
  if (place.value) places.set(props.level, { box: place.value, leave: () => { jobs.value?.focus() } })
}
watch([place, () => places.has(props.level)], ([mine, had], before) => {
  if (!mine && before[0] && places.get(props.level)?.box === before[0]) places.delete(props.level)
  if (mine && !had) take()
}, { flush: 'post' })
onBeforeUnmount(() => { if (here.value) places.delete(props.level) })
usePartKeys({
  name: 'In JupyterLab', at: () => (here.value ? place.value : null), leaves: HANDED, later: 'Alt+E goes into JupyterLab, where nearly every key is its own.',
  lines: () => [['JupyterLab’s own keys', 'Ctrl+Shift+H']],
})
</script>

<template>
  <section class="page">
    <div class="row lab-head">
      <div class="grow">
        <PageTitle ref="heading" tabindex="-1">Notebooks</PageTitle>
        <div class="muted" :title="server ? wholeMoment(server.since) : undefined">
          <template v-if="server">JupyterLab for {{ name }} · running since <TimeOf :at="server.since" /> · rooted at the notebooks scope · kernels on main’s Python, locked to {{ name }}</template>
          <template v-else-if="server === undefined">Asking whether JupyterLab runs for {{ name }}…</template>
        </div>
      </div>
      <template v-if="server">
        <RouterLink class="button" :to="pageIn(level, 'storage')">Browse other scopes</RouterLink>
        <KeyButton act="intoLab" :unavailable="here ? null : 'It shows on the other side'" @press="enter(level)">In and out of JupyterLab</KeyButton>
        <KeyButton act="stopLab" look="danger" :unavailable="stopping ? 'It is being stopped' : null" @press="askToStop">Stop</KeyButton>
      </template>
      <KeyButton act="openInCode" look="main" :unavailable="noCode" @press="openInCode">Open in VS Code</KeyButton>
    </div>
    <ErrorBox v-if="refused" :issue="refused" />
    <div v-if="kept.length" class="card lab-ended" role="status">
      <b>The console {{ lab?.isCut ? 'was started again' : 'has stopped' }}, so this can’t be saved from the page below: {{ names(kept) }}</b>
      <span>It stays in this tab for as long as the tab is open. Copy it from there, then reload this tab: JupyterLab runs on, with its kernels, and shows anew.</span>
    </div>
    <div v-else-if="server && !server.answers" class="card lab-ended" role="status">
      <b>JupyterLab for {{ name }} does not answer now</b>
      <span>It still runs (process {{ server.pid }}): a busy computer can do that, or one that was asleep. The page below goes on once it answers. Stop ends it, with every kernel it runs.</span>
    </div>
    <div v-if="lab?.notOpened" class="card lab-ended" role="status">
      <b>JupyterLab did not open {{ visible(lab.notOpened) }}</b>
      <span>It is in the notebooks scope, unless it was moved since: open it from JupyterLab’s list of files, at the left.</span>
    </div>
    <ErrorBox v-if="missing" :issue="missing"><span><template v-if="wants"><span class="mono">notebooks/{{ visible(wants) }}</span> is made, and opens here then. </template><template v-else>Then open this page again. </template>VS Code opens the same notebooks without it.</span></ErrorBox>
    <template v-else-if="server === null">
      <div v-if="lab" class="card lab-ended" role="status">
        <b>JupyterLab has ended for {{ name }}, and this is not saved: {{ names(lab.unsaved) }}</b>
        <span>Start it again and the page below goes on with it: save it there. What its kernels held in memory is gone.</span>
        <div class="row"><KeyButton act="startLab" look="main" :unavailable="archived ?? (starting ? 'It is starting' : null)" @press="begin">Start JupyterLab</KeyButton></div>
      </div>
      <div v-else-if="starting" class="empty" role="status"><b>Starting JupyterLab for {{ name }}…</b><span>It takes some seconds, and opens here{{ wants ? `, with ${visible(wants)}` : '' }}.</span></div>
      <EmptyState v-else :title="`JupyterLab is not running for ${name}`">
        <span>
          Start it and it opens here, rooted at {{ name }}’s notebooks scope, with its kernels on main’s Python and
          locked to {{ name }}. Or open the same notebooks in VS Code.
        </span>
        <span class="row">
          <KeyButton act="startLab" look="main" :unavailable="archived" @press="begin">Start JupyterLab</KeyButton>
          <KeyButton alike :unavailable="noCode" @press="openInCode">Open in VS Code</KeyButton>
        </span>
        <TypedCommand :command="`--tenant ${level} notebook start`" />
      </EmptyState>
    </template>
    <div v-if="lab" class="lab-and-jobs">
      <!-- the focus that comes here goes on into JupyterLab, which is drawn over it -->
      <div ref="place" class="lab-place" :tabindex="here ? 0 : -1" role="group" :aria-label="`JupyterLab for ${name}. Alt+E goes in and out.`" @focus="here && enter(level)">
        <EmptyState v-if="taken" title="JupyterLab shows on the other side">
          <span>It is one page, so it shows once.</span>
          <span class="row"><KeyButton alike @press="take">Show it here</KeyButton></span>
        </EmptyState>
        <span v-else class="muted">Opening JupyterLab{{ wants ? ` with ${visible(wants)}` : '' }}…</span>
      </div>
      <NotebookJobs ref="jobs" :level="level" :notebook="lab.notebook" />
    </div>
    <p v-if="here" class="muted small">In JupyterLab every key is its own, but for F1, Ctrl+K, Ctrl+Shift+Space, Alt+1 to 9, and Alt+E, which goes out of it to its jobs and in again.</p>
    <ConfirmBox
      v-if="asking" over danger :title="asking.first ? `Stop JupyterLab for ${name}?` : 'Stop it, and lose what is not saved?'"
      :by="asking.first ? 'confirm' : 'yes'" keep="Keep it running" does="Stop" @keep="asking = null" @act="stop"
    >
      <ul v-if="asking.first">
        <li>Every kernel it runs ends, and what they hold in memory is gone: variables, and a cell that runs now.</li>
        <li v-if="asking.unsaved.length">These are saved first: {{ names(asking.unsaved) }}.</li>
        <li>A running job goes on, and the notebook’s next <code>toft.init()</code> takes it over. An open cursor closes.</li>
      </ul>
      <span v-else>Not saved: {{ names(asking.unsaved) }}. JupyterLab may say why: look at it before you stop it.</span>
    </ConfirmBox>
  </section>
</template>
