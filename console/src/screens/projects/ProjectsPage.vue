<script setup lang="ts">
// Screen 24: a level's projects, with how the last lint and test of each went, where git stands in
// it and what is behind. Git is asked beside the rest, as a slow one would hold back the list.
import { computed, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import PageTitle from '../../components/PageTitle.vue'
import SaidWords from '../../components/SaidWords.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { holds, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { inWords, many, number, visible } from '../../text'
import { wholeMoment } from '../../time'
import { useKept } from '../../visits'
import NewProject from './NewProject.vue'
import type { GitLine, Line, Listed } from './shapes'
import { gitOf, outdatedOf } from './words'
import WentWord from './WentWord.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Listed | null>(null)
useKept('projects', found)
/** Asked four times less often once an answer was slow: many projects, on a busy computer. */
const SLOW = 2000 // ms
function paced<T>(every: number, path: string[]) {
  let slow = false
  return {
    ask: async (signal: AbortSignal): Promise<T> => {
      const began = performance.now()
      const answer = await get<T>(inLevel(props.level, ...path), {}, signal)
      slow = performance.now() - began > SLOW
      return answer
    },
    every: () => (slow ? 4 : 1) * every,
  }
}
const { failure, now } = usePoll<Listed>({
  ...paced(15_000, ['projects']),
  got: (answer) => { found.value = answer },
  whenShown: true,
})
const git = shallowRef<Record<string, GitLine>>({})
useKept('git', git)
usePoll<{ projects: GitLine[] }>({
  ...paced(30_000, ['projects', 'git']),
  got: ({ projects }) => { git.value = Object.fromEntries(projects.map((one) => [one.scope, one])) },
  whenShown: true,
  key: () => found.value?.projects.length,
})

const lines = computed(() => found.value?.projects ?? [])
const says = computed(() => {
  const failing = lines.value.filter(({ last }) => last.test && !last.test.passed).length
  const lacking = lines.value.filter(({ missing }) => missing?.length).length
  return [`${many(lines.value.length, 'project')} in ${name.value}`, failing && `${number(failing)} failing ${failing === 1 ? 'its' : 'their'} tests`,
    lacking && `${number(lacking)} missing template parts`].filter(Boolean).join(' · ')
})

const { filters, filtered, pick, clear, typing } = useFilters(['kind', 'stage'], ['text'])
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const [UNREAD, NO_STAGE] = ['unread', 'none'] // no kind can be read; no stage was set
const kindOf = (line: Line) => line.kind ?? UNREAD
const stageOf = (line: Line) => line.stage ?? NO_STAGE
const choices = (of: (line: Line) => string, picked: string) => {
  const count = new Map<string, number>()
  for (const line of lines.value) count.set(of(line), (count.get(of(line)) ?? 0) + 1)
  if (picked && !count.has(picked)) count.set(picked, 0) // it is there to be taken back
  return [...count]
}
const chips = computed(() => ([['kind', 'Kind', kindOf], ['stage', 'Stage', stageOf]] as const).map(([filter, label, of]) =>
  ({ filter, label, all: lines.value.length, options: choices(of, filters.value[filter]) })))
const saidOfChip = (value: string) => (value === UNREAD ? 'not readable' : value === NO_STAGE ? 'none' : inWords(value))
const rows = computed(() => {
  const words = wordsOf(filters.value.text)
  return lines.value.filter((line) => (!filters.value.kind || kindOf(line) === filters.value.kind) && (!filters.value.stage || stageOf(line) === filters.value.stage)
    && holds(`${line.scope}\n${line.purpose ?? ''}`, words))
})
const gitSaid = ({ scope }: Line) => {
  const its = git.value[scope]
  return !its ? '…' : its.problem ? 'can’t be read' : gitOf(its)
}
const making = ref(false)
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <PageTitle>Projects</PageTitle>
        <div class="muted">{{ found ? says : `The projects of ${name}.` }}</div>
      </div>
      <KeyButton v-if="found" act="add" look="main" :unavailable="notActive(level)" @press="making = true">New project</KeyButton>
    </div>
    <NewProject v-if="making" :level="level" @made="now" @cancel="making = false" />
    <EmptyState v-if="found && !lines.length" :title="`No projects in ${name} yet`">
      <span>A project is a folder you work on in VS Code, with its own venv, tests and git. Make one from the template with New project, and it is ready to lint, test and debug.</span>
    </EmptyState>
    <template v-if="lines.length">
      <div class="row">
        <label class="field short">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="text" type="search" aria-label="Filter projects" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Name or purpose">
          <KeyHint act="filter" />
        </label>
        <div v-for="{ filter, label, all, options } in chips" :key="filter" class="row tight project-chips" role="group" :aria-label="label">
          <span class="choices-name bare">{{ label }}</span>
          <KeyButton alike look="chip" :current="!filters[filter]" @press="pick({ [filter]: '' })">All<span class="count">{{ number(all) }}</span></KeyButton>
          <KeyButton v-for="[value, count] in options" :key="value" alike look="chip" :current="filters[filter] === value" @press="pick({ [filter]: value })">{{ saidOfChip(value) }}<span class="count">{{ number(count) }}</span></KeyButton>
        </div>
        <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear filters</KeyButton>
      </div>
      <div v-if="rows.length" class="scroll">
        <table class="projects-list" aria-label="Projects">
          <thead><tr><th v-for="head in ['Project', 'Kind', 'Stage', 'Last lint', 'Last test', 'Git', 'Python']" :key="head" scope="col">{{ head }}</th></tr></thead>
          <tbody>
            <tr v-for="line in rows" :key="line.id" :data-row="line.id">
              <td>
                <RouterLink class="mono strong" :to="pageIn(level, 'projects', line.scope)">{{ visible(line.scope) }}</RouterLink>
                <div v-if="line.purpose" class="muted small clamped">{{ visible(line.purpose) }}</div>
                <div v-if="line.problem" class="small project-bad"><SaidWords :text="line.problem.message" /></div>
                <div v-else-if="line.missing?.length" class="small project-behind">lacks {{ visible(line.missing.join(', ')) }}</div>
              </td>
              <td>{{ line.kind ? visible(line.kind) : '–' }}</td>
              <td><StagePill v-if="line.stage" :stage="line.stage" /><span v-else class="muted">–</span></td>
              <td v-for="(went, what) in line.last" :key="what">
                <template v-if="went">
                  <WentWord :went="went" />
                  <div class="muted small"><TimeOf :at="went.finished_at" /></div>
                </template>
                <span v-else class="muted">not run</span>
              </td>
              <td><span class="mono small" :title="visible((git[line.scope]?.problem ?? git[line.scope]?.unseen)?.message ?? '')">{{ visible(gitSaid(line)) }}</span></td>
              <td>{{ visible(line.python ?? '–') }}<div v-if="line.outdated?.packages.length" class="muted small" :title="`asked ${wholeMoment(line.outdated.asked_at)}`">{{ outdatedOf(line.outdated.packages) }}</div></td>
            </tr>
          </tbody>
        </table>
      </div>
      <EmptyState v-else title="No projects match these filters"><span>Clear them to see all {{ number(lines.length) }}.</span></EmptyState>
      <p v-if="found?.more" class="small"><b>{{ many(found.more, 'more project') }} are not on this page:</b> <TypedCommand :command="`--tenant ${level} storage list --kind project`" /> lists them all.</p>
      <p class="muted small">Last lint and test are the runs toft started. Work on a project in VS Code; main reaches it only through storage, and the project holds no pointer to toft. Reading this page records no run, and asks nothing of the network.</p>
    </template>
    <p v-else-if="!found && !failure" class="muted">Asking for the projects of {{ name }}…</p>
  </section>
</template>
