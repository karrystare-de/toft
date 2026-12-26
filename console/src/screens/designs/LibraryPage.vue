<script setup lang="ts">
// Screen 16: every design of a level, and personal's read-only beside them, in a table or by its
// stage: with its initiatives, the projects that implement it, its baseline and how far its checklist
// is.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import ChoiceRow, { type Choice } from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import StagePill from '../../components/StagePill.vue'
import StatusPill from '../../components/StatusPill.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { monthDay } from '../../days'
import { useFilters } from '../../filters'
import { useFilterKey, useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { usePoll } from '../../poll'
import { inWords, visible } from '../../text'
import { ago, midnight, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import { titleOf } from '../documents/shapes'
import { nameOf } from '../initiatives/initiatives'
import ChecklistBar from './ChecklistBar.vue'
import { saidOf, useInitiatives } from './initiatives'
import { allOf, ARCHIVED, type Library, type Line, many, STAGES } from './shapes'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const inTenant = computed(() => props.level !== 'personal')

const NARROWS = ['title', 'stages', 'initiative', 'project', 'implemented', 'level'] as const
const { filters, pick, one, typing } = useFilters(['stages', 'initiative', 'project', 'implemented', 'level', 'sort', 'show'] as const, ['title'])
const filtered = computed(() => NARROWS.some((filter) => filters.value[filter]) || !!text.value.trim())
const text = typing('title')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const ofLevel = one('level')
const initiative = one('initiative')
const byStage = computed(() => filters.value.show === 'stages')
const show = (as: '' | 'stages') => pick({ show: as })
useKey(() => 'view', () => void show(byStage.value ? '' : 'stages'), { does: () => (byStage.value ? 'Show as a table' : 'Show by stage') })
function clear(): void {
  text.value = ''
  void pick({ title: '', stages: '', initiative: '', project: '', implemented: '', level: '' })
}

const library = shallowRef<Library | null>(null)
useKept('library', library)
/** What the list is asked for: how it shows is no part of it. */
const question = computed(() => Object.fromEntries(Object.entries(filters.value).filter(([filter]) => filter !== 'show')))
const { rows, more, failure, loading, loadingMore, full, loadMore } = useSortedList<Line, Record<string, string>>({
  question: () => question.value,
  ask: async (of, limit, signal) => {
    const found = await get<Library>(inLevel(props.level, 'designs'), { ...of, limit }, signal)
    if (!signal.aborted) library.value = found
    return { rows: found.designs, more: found.found > found.designs.length }
  },
  every: () => 10_000,
})
/** Every design, for the line above, whatever the filters leave. */
const whole = shallowRef<Library | null>(null)
useKept('whole', whole)
usePoll<Library>({
  ask: (signal) => get(inLevel(props.level, 'designs'), { limit: 1 }, signal),
  got: (answer) => { whole.value = answer },
  every: () => 30_000,
})
const summary = computed(() => {
  if (!whole.value) return `Asking for the designs of ${name.value}…`
  const { open } = whole.value
  const where = inTenant.value ? `${name.value} and Personal` : name.value
  return `${many(allOf(whole.value), 'design')} in ${where}${open ? ` · ${open} designed with checklist lines still open` : ''}`
})

const picked = computed(() => filters.value.stages.split(',').filter(Boolean))
const counts = computed(() => new Map(library.value?.counts.map(({ stage, designs }) => [stage, designs])))
const stages = computed(() => [...STAGES, ...picked.value.filter((stage) => !(STAGES as readonly string[]).includes(stage))])
function toggle(stage: string): void {
  const now = picked.value.includes(stage) ? picked.value.filter((each) => each !== stage) : [...picked.value, stage]
  void pick({ stages: stages.value.filter((each) => now.includes(each)).join(',') })
}
const columns = computed(() => (picked.value.length ? stages.value.filter((stage) => picked.value.includes(stage)) : STAGES.filter((stage) => stage !== ARCHIVED))
  .map((stage) => ({ stage, count: counts.value.get(stage) ?? 0, cards: rows.value.filter((line) => line.stage === stage) })))

/** One list for the two filters: whether a project implements it (`has`, `none`), and which one. */
const project = computed({
  get: () => (filters.value.project ? `named ${filters.value.project}` : { yes: 'has', no: 'none' }[filters.value.implemented] ?? ''),
  set: (value: string) => void pick({
    project: value.startsWith('named ') ? value.slice(6) : '',
    implemented: { has: 'yes', none: 'no' }[value] ?? '',
  }),
})
const projects = computed(() => [...new Set([...library.value?.projects.map((each) => each.name) ?? [], ...(filters.value.project ? [filters.value.project] : [])])])
const offered = useInitiatives(() => props.level, () => 30_000)
/** The one that is picked stays, also when it was put away since. */
const initiatives = computed(() => {
  const all = (offered.value ?? []).map((each): [string, string] => [each.id, saidOf(each, inTenant.value)])
  const { value: picked } = initiative
  if (picked && picked !== 'none' && !all.some(([id]) => id === picked)) all.push([picked, offered.value ? 'One that is not listed any more' : '…'])
  return all
})
const LEVELS = computed((): Choice[] => [{ value: '', label: 'All' }, { value: 'tenant', label: name.value }, { value: 'personal', label: 'Personal' }])

const HEADS = [['Design', 'title', 'ascending'], ['Stage', 'stage', 'ascending'], ['Initiative', null], ['Project', null], ['Baseline', null], ['Checklist', 'checklist', 'descending'], ['Updated', '', 'descending']] as const
const isPersonals = (line: Line) => inTenant.value && line.level === 'personal'
const day = (iso: string | null) => monthDay(wholeMoment(iso).slice(0, 10), midnight())
const sinceOf = ({ since }: Line) => (since ? `${many(since, 'version')} since` : 'the last version')
</script>

<template>
  <section class="page">
    <div class="row">
      <div class="grow">
        <h1>Design library</h1>
        <div class="muted">{{ summary }}</div>
      </div>
      <div class="segments" role="group" aria-label="Show as">
        <KeyButton alike look="segment" :current="!byStage" @press="show('')">Table</KeyButton>
        <KeyButton alike look="segment" :current="byStage" @press="show('stages')">By stage</KeyButton>
        <KeyHint act="view" />
      </div>
      <RouterLink class="button main" :to="pageIn(level, 'designs', 'new')"><ShapeIcon shape="plus" />New design</RouterLink>
    </div>
    <div v-if="notActive(level)" class="personal-note">{{ notActive(level) }}</div>
    <div class="row" role="group" aria-label="Stage">
      <span class="muted small">Stage</span>
      <KeyButton v-for="stage in stages" :key="stage" alike look="chip" :on="picked.includes(stage)" @press="toggle(stage)">{{ inWords(stage) }} <span v-if="library" class="count">{{ counts.get(stage) ?? 0 }}</span></KeyButton>
    </div>
    <div class="row">
      <label class="field short">
        <ShapeIcon shape="search" />
        <input ref="textBox" v-model="text" type="search" aria-label="Filter designs" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Filter by title">
        <KeyHint act="filter" />
      </label>
      <label class="labelled">
        <span class="muted small">Initiative</span>
        <select v-model="initiative" class="of-initiative" aria-label="Initiative">
          <option value="">Any</option><option value="none">No initiative</option>
          <option v-for="[id, called] in initiatives" :key="id" :value="id">{{ called }}</option>
        </select>
      </label>
      <label class="labelled">
        <span class="muted small">Project</span>
        <select v-model="project" aria-label="Project">
          <option value="">Any</option><option value="has">Has a project</option><option value="none">No project yet</option>
          <option v-for="each in projects" :key="each" :value="`named ${each}`">{{ visible(each) }}</option>
        </select>
      </label>
      <ChoiceRow v-if="inTenant" v-model="ofLevel" name="Level" act="level" :choices="LEVELS" chips named />
      <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear filters</KeyButton>
      <span v-if="!loading && library" class="muted small" data-rest>{{ rows.length }} of {{ library.found }} shown</span>
    </div>
    <template v-if="rows.length">
      <div v-if="!byStage" class="scroll">
        <table class="designs">
          <thead>
            <tr>
              <th v-for="[label, sort, way] in HEADS" :key="label" scope="col" :aria-sort="sort !== null && filters.sort === sort ? way : undefined">
                <KeyButton v-if="sort !== null" alike look="head" @press="pick({ sort })">{{ label }}<span v-if="filters.sort === sort" aria-hidden="true">{{ way === 'ascending' ? '↑' : '↓' }}</span></KeyButton>
                <template v-else>{{ label }}</template>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="line in rows" :key="line.id" :data-row="line.id">
              <td>
                <div class="named">
                  <LevelDot :personal="line.level === 'personal'" :read-only="isPersonals(line)" />
                  <span class="design-name">
                    <RouterLink class="strong" :title="line.title.length > 60 ? visible(titleOf(line)) : undefined" :to="pageIn(level, 'design', line.id)">{{ visible(titleOf(line)) }}</RouterLink>
                    <span class="muted small">{{ visible(line.template) }}{{ isPersonals(line) ? ' · Personal, read-only' : '' }}</span>
                  </span>
                  <StatusPill v-if="line.status !== 'active'" :status="line.status" />
                </div>
              </td>
              <td><StagePill :stage="line.stage" /></td>
              <td>
                <template v-for="(each, at) in line.initiatives ?? []" :key="each.id">{{ at ? ', ' : '' }}<template v-if="inTenant && each.id.startsWith('personal:')"><LevelDot personal />{{ ' ' }}</template><RouterLink :to="openIn(level, { id: each.id, type: 'initiative' })">{{ nameOf(each) }}</RouterLink></template>
                <span v-if="!line.initiatives?.length" class="muted">{{ line.initiatives ? 'none' : 'not known' }}</span>
              </td>
              <td><span v-if="line.projects.length">{{ visible(line.projects.join(', ')) }}</span><span v-else class="muted">none yet</span></td>
              <td><span v-if="line.baseline" :title="`${wholeMoment(line.baseline_saved_at)}, ${sinceOf(line)}`">v{{ line.baseline }} · {{ day(line.baseline_saved_at) }}</span><span v-else class="muted">none yet</span></td>
              <td><ChecklistBar :ticked="line.ticked" :lines="line.lines" /></td>
              <td><span class="muted" :title="wholeMoment(line.updated)">{{ ago(line.updated) }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="board by-stage">
        <section v-for="{ stage, count, cards } in columns" :key="stage" class="column" :aria-label="`${inWords(stage)}: ${count}`">
          <div class="row"><b class="grow"><StagePill :stage="stage" /></b><span class="count">{{ count }}</span></div>
          <div v-for="line in cards" :key="line.id" class="card design-card" :data-row="line.id">
            <div class="named">
              <LevelDot :personal="line.level === 'personal'" :read-only="isPersonals(line)" />
              <RouterLink class="strong" :to="pageIn(level, 'design', line.id)">{{ visible(titleOf(line)) }}</RouterLink>
            </div>
            <span class="muted small">{{ visible(line.template) }}</span>
            <ChecklistBar :ticked="line.ticked" :lines="line.lines" />
            <span class="muted small">{{ line.baseline ? `baseline v${line.baseline} · ${day(line.baseline_saved_at)}` : 'no baseline yet' }}</span>
          </div>
          <span v-if="count > cards.length" class="muted small">{{ count - cards.length }} more</span>
        </section>
      </div>
    </template>
    <EmptyState v-else-if="!loading && !failure && filtered" title="No design matches these filters">
      <span>Clear them, or pick other stages: archived ones are left out until you pick that one.</span>
    </EmptyState>
    <EmptyState v-else-if="!loading && !failure" :title="`No designs in ${name} yet`">
      <span>
        A design is written down before the building starts: its options, the decision and its risks. New design makes one from a template, or
        <TypedCommand :command="`--tenant ${level} docs new TITLE --kind design`" />.
      </span>
    </EmptyState>
    <p v-else-if="loading && !failure" class="muted">Asking for the designs of {{ name }}…</p>
    <div v-if="more && rows.length" class="row">
      <KeyButton v-if="!full" act="showMore" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More designs</KeyButton>
      <span v-else class="muted">The list stops at {{ MOST }}: a filter finds the others.</span>
    </div>
    <p v-if="rows.length" class="muted small">
      Baseline: the version that was agreed on. Checklist: the review checklist of each design’s template.
      <template v-if="inTenant">Personal’s designs are read-only here: open Personal to change them.</template>
    </p>
  </section>
</template>
