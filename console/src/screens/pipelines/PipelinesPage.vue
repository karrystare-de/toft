<script setup lang="ts">
// Screen 22: a level's pipelines with how the last run of each went and what is newer than it read,
// what needs a look first, and personal's read-only beside them.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import DraftLine from '../../components/DraftLine.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageTitle from '../../components/PageTitle.vue'
import SaidWords from '../../components/SaidWords.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import TimedWords from '../../components/TimedWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useDraft } from '../../drafts'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { holds, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { statusLabel } from '../../status'
import { many, number, visible } from '../../text'
import { timed, when, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { openNamed } from '../artifacts/address'
import { isToOpen } from './newone'
import NewPipeline from './NewPipeline.vue'
import type { LastRun, Line, Listed } from './shapes'
import { besidesNewer, inOrder, inputsOf, isIn, isRunning, NEVER, NEWER, noteOf, tookOf, versionOf, whereOf } from './words'

const props = defineProps<{ level: string }>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Listed | null>(null)
useKept('pipelines', found)
const { failure } = usePoll<Listed>({
  ask: (signal) => get(inLevel(props.level, 'pipelines'), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => (lines.value.some(({ last }) => last && isRunning(last)) ? 3000 : 15_000),
})
const lines = computed(() => inOrder(found.value?.pipelines ?? []))
const theirs = (line: Line) => line.name.startsWith('personal:')
const own = computed(() => lines.value.filter((line) => !theirs(line)))
const says = computed(() => {
  if (!found.value) return `The pipelines of ${name.value}.`
  const others = lines.value.length - own.value.length
  return `${many(own.value.length, 'pipeline')} in ${name.value}${others ? `, and ${number(others)} of Personal’s, read-only here` : ''}.`
})

const { filters, filtered, pick, clear, typing } = useFilters(['show'], ['text'])
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const SHOWS = [['', 'All'], ['failed', 'Failed'], ['running', 'Running'], ['success', 'Succeeded'], ['stopped', 'Stopped'], [NEVER, 'Never run'], [NEWER, 'Inputs newer']] as const
const count = (group: string) => (group ? lines.value.filter((line) => isIn(group, line)).length : lines.value.length)
/** What a stop is counted as shows once there is one: most levels have none. */
const shows = computed(() => SHOWS.filter(([group]) => group !== 'stopped' || count(group) || filters.value.show === group))
const words = computed(() => wordsOf(filters.value.text))
const others = (line: Line) => [line.name, line.description ?? '', ...line.writes].join('\n')
const rows = computed(() => lines.value.filter((line) =>
  (!filters.value.show || isIn(filters.value.show, line)) && holds([others(line), ...line.reads].join('\n'), words.value)))
/** The tables and queries it reads that a word was found in, when nothing else that shows has it. */
const readsIt = (line: Line) => line.reads.filter((one) => words.value.some((word) => holds(one, [word]) && !holds(others(line), [word])))

/** What a list of those with newer inputs leaves out. */
const besides = computed(() => (filters.value.show === NEWER ? besidesNewer(own.value) : ''))

/** The first of the level's own that failed: what is wrong stands above the list. */
const bad = computed(() => (filtered.value ? undefined : own.value.find(({ last }) => last?.status === 'failed')))
const at = (line: Line) => pageIn(props.level, 'pipelines', line.name)
const ranAt = (last: LastRun) => [timed(last.started_at), isRunning(last) ? 'now' : tookOf(last)].filter(Boolean).join(' · ')
const before = (line: Line) => [...line.before].reverse()

const stopped = computed(() => notActive(props.level))
const adding = ref(isToOpen(props.level))
const addButton = useTemplateRef('addButton')
const draft = useDraft(() => ({ level: props.level, save: 'pipeline.new', name: 'a new pipeline' }))
/** Its notebook is where the work goes on: unless its reader went elsewhere meanwhile. */
async function opened(): Promise<void> {
  adding.value = false
  if (router.currentRoute.value.path === pageIn(props.level, 'pipelines')) await router.push(pageIn(props.level, 'notebooks'))
}

const barsSaid = (line: Line) => before(line).map(({ started_at: moment, status }) => `${when(moment)} ${statusLabel(status)}`).join(', ')
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Pipelines</PageTitle>
        <div class="muted">{{ says }}</div>
      </div>
      <KeyButton ref="addButton" act="add" look="main" :unavailable="stopped" @press="adding = true">New pipeline…</KeyButton>
    </div>
    <div v-if="stopped" class="personal-note">{{ stopped }}</div>
    <DraftLine v-if="!adding" :draft="draft" opens="New pipeline" :fixed="stopped" @gone="addButton?.focus()" />
    <NewPipeline v-else-if="draft.isKnown" :level="level" :draft="draft" @cancel="adding = false" @made="opened" />
    <EmptyState v-if="found && !own.length" :title="`No pipelines in ${name} yet`">
      <span>A pipeline reads a source, reshapes its rows and writes them to a lake table, as one run you can repeat. Say what it reads and where it writes, and toft makes a notebook with those steps.</span>
      <KeyButton alike look="main" :unavailable="stopped" @press="adding = true">New pipeline…</KeyButton>
    </EmptyState>
    <template v-if="lines.length">
      <section v-if="bad?.last" class="card run-told is-failed" aria-label="What needs a look">
        <div class="row">
          <div class="stack grow">
            <span><b><span class="mono">{{ visible(bad.name) }}</span> failed <TimeOf :at="bad.last.started_at" /></b> <template v-if="bad.last.failed">in step <span class="mono">{{ visible(bad.last.failed) }}</span></template><template v-else>{{ whereOf(bad.last) }}</template></span>
            <span v-if="bad.last.error"><SaidWords :text="bad.last.error.message" /></span>
            <b v-if="bad.last.writes.length">Already written: {{ visible(bad.last.writes.map(versionOf).join(', ')) }}</b>
          </div>
          <KeyButton act="openBad" look="main" @press="router.push(at(bad))">See what happened</KeyButton>
        </div>
      </section>
      <div class="row">
        <label class="field grow">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="text" type="search" aria-label="Filter pipelines" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Filter by name, table or query">
          <KeyHint act="filter" />
        </label>
        <div class="row tight run-chips" role="group" aria-label="Which pipelines">
          <KeyButton v-for="[group, label] in shows" :key="group" alike look="chip" :current="filters.show === group" @press="pick({ show: group })">{{ label }}<span class="count">{{ number(count(group)) }}</span></KeyButton>
        </div>
        <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear</KeyButton>
      </div>
      <p v-if="besides" class="muted small">{{ besides }}</p>
      <div v-if="rows.length" class="scroll">
        <table class="pipelines" aria-label="Pipelines">
          <thead><tr><th scope="col">Pipeline</th><th scope="col">Last run</th><th scope="col">Inputs</th><th scope="col">Runs before it</th><th scope="col">Writes</th></tr></thead>
          <tbody>
            <tr v-for="line in rows" :key="line.id" :data-row="line.id">
              <td>
                <div class="named">
                  <LevelDot :personal="theirs(line) || level === 'personal'" said />
                  <RouterLink class="mono strong" :to="at(line)">{{ visible(line.name) }}</RouterLink>
                  <span class="muted small">rev {{ line.rev }}</span>
                </div>
                <div v-if="line.description" class="muted small clamped">{{ visible(line.description) }}</div>
                <div v-if="readsIt(line).length" class="muted small clamped">reads {{ visible(readsIt(line).join(', ')) }}</div>
              </td>
              <td>
                <template v-if="line.last">
                  <StatusPill :status="line.last.status" />
                  <span class="after small"><TimedWords :text="ranAt(line.last)" /></span>
                </template>
                <span v-else class="pill is-quiet">never run</span>
                <div v-if="noteOf(line).text" class="small" :class="`went-${noteOf(line).look}`"><TimedWords :text="visible(noteOf(line).text)" /></div>
              </td>
              <td class="small" :title="line.inputs.last_good_at ? `Compared with what the run of ${wholeMoment(line.inputs.last_good_at)} read` : undefined">
                <div v-for="{ text: said, look } in inputsOf(line.inputs)" :key="said" :class="`went-${look}`"><TimedWords :text="visible(said)" /></div>
              </td>
              <td>
                <span v-if="line.before.length" class="ran-bars" role="img" :aria-label="barsSaid(line)">
                  <span v-for="one in before(line)" :key="one.run_id" class="ran-bar" :class="`ran-${one.status}`" :title="`${wholeMoment(one.started_at)}: ${visible(statusLabel(one.status))}`" />
                </span>
                <span v-else class="muted small">none</span>
              </td>
              <td>
                <div v-for="table in line.writes" :key="table"><RouterLink class="mono" :to="openNamed(level, 'lake_table', table)">{{ visible(table) }}</RouterLink></div>
                <span v-if="!line.writes.length" class="muted">–</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <EmptyState v-else title="No pipelines match these filters"><span>Clear them to see all {{ number(lines.length) }}.</span></EmptyState>
      <p v-if="found?.more" class="small"><b>{{ many(found.more, 'more pipeline') }} are not on this page:</b> <TypedCommand :command="`--tenant ${level} pipeline list`" /> lists them all.</p>
      <p v-if="own.length" class="muted small">A pipeline is written in a notebook and kept with <code>p.save()</code>. toft never starts one by itself: a run starts here, in a notebook, or from the command line. Reading this page records no run.</p>
    </template>
    <p v-else-if="!found && !failure" class="muted">Asking for the pipelines of {{ name }}…</p>
  </section>
</template>
