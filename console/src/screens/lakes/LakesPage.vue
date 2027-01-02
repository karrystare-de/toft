<script setup lang="ts">
// Screen 19: a level's lakes with their tables, and personal's read-only beside them. The names
// come at once, and what there is to say of each table after them, a part at a time.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import PageTitle from '../../components/PageTitle.vue'
import SaidWords from '../../components/SaidWords.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TimeOf from '../../components/TimeOf.vue'
import TimedWords from '../../components/TimedWords.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { holds, wordsOf } from '../../marks'
import { usePoll } from '../../poll'
import { many, number, visible } from '../../text'
import { timed } from '../../time'
import { useKept } from '../../visits'
import { useFacts, useLast } from './facts'
import type { Fact, Lake, Lakes } from './shapes'
import { type Group, type Judged, trustIn } from './trust'
import TrustPill from './TrustPill.vue'
import { bare, firstOf, writer } from './words'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const fixed = computed(() => notActive(props.level))

const found = shallowRef<Lakes | null>(null)
useKept('lakes', found)
const { failure } = usePoll<Lakes>({
  ask: (signal) => get(inLevel(props.level, 'lakes'), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => 15_000,
})
const lakes = computed(() => found.value?.lakes ?? [])
const { facts, left } = useFacts(props.level, () => lakes.value.flatMap(({ tables }) => tables.map(({ table }) => table)))
const { last } = useLast(props.level)

const { filters, filtered, pick, clear, typing } = useFilters(['show'], ['text'])
const SHOWS: [Group | '', string][] = [['', 'All'], ['look', 'Need a look'], ['kept', 'Contract kept'], ['none', 'No contract']]
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)

interface Line { table: string; artifact: string | null; fact: Fact | undefined; judged: Judged | null; group: Group | null; at: string[] }
const lines = computed(() => new Map(lakes.value.map((lake) => [lake.alias, lake.tables.map(({ table, artifact_id: artifact }): Line => {
  const fact = facts.value.get(table)
  const judged = fact ? trustIn(fact, last.value, Date.now(), lake.personal) : null
  return { table, artifact, fact, judged, group: judged?.group ?? null, at: [] }
})])))
const all = computed(() => [...lines.value.values()].flat())
const count = (group: Group | '') => (group ? all.value.filter((line) => line.group === group).length : all.value.length)

const words = computed(() => wordsOf(filters.value.text))
/** The line, with the columns that hold those of the words that nothing else of it has; undefined
 * when it is no answer. */
function answering(line: Line): Line | undefined {
  if (filters.value.show && line.group !== filters.value.show) return undefined
  const said = `${line.table}\n${line.fact?.note ?? ''}`
  const left = words.value.filter((word) => !holds(said, [word]))
  if (!left.length) return line
  const at = line.fact?.columns.filter((column) => left.some((word) => holds(column, [word]))) ?? []
  return holds(at.join('\n'), left) ? { ...line, at } : undefined
}
const [FIRST, MORE] = [50, 200] // rows of a lake
const longer = shallowRef<Record<string, number>>({})
useKept('longer', longer)
interface Part { lake: Lake; rows: Line[]; found: number }
const parts = computed(() => lakes.value.flatMap((lake): Part[] => {
  const rows = (lines.value.get(lake.alias) ?? []).flatMap((line) => answering(line) ?? [])
  if (!rows.length && filtered.value) return []
  // first what needs a look: the rest keeps its order
  const sorted = [...rows.filter(({ group }) => group === 'look'), ...rows.filter(({ group }) => group !== 'look')]
  return [{ lake, rows: sorted.slice(0, longer.value[lake.alias] ?? FIRST), found: rows.length }]
}))
const further = ({ lake, rows }: Part) => { longer.value = { ...longer.value, [lake.alias]: rows.length + MORE } }

const own = computed(() => lakes.value.filter(({ personal }) => !personal))
const theirs = computed(() => lakes.value.length - own.value.length)
const says = computed(() => {
  if (!found.value) return `The lakes of ${name.value}.`
  const tables = own.value.reduce((sum, { tables: some }) => sum + some.length, 0)
  const said = `${many(tables, 'table')} in ${many(own.value.length, 'lake')} of ${name.value}`
  const look = count('look')
  return `${said}${theirs.value ? `, and ${number(theirs.value)} of Personal’s lakes, read-only here` : ''}.${look ? ` ${number(look)} need${look === 1 ? 's' : ''} a look before you use ${look === 1 ? 'it' : 'them'}.` : ''}`
})
function under({ fact, at }: Line): string {
  if (!fact) return '…'
  const [a, b] = at
  if (a !== undefined) {
    const named = at.length === 1 ? `column ${a}` : `columns ${a}${at.length === 2 ? ` and ${b}` : `, ${b} and ${number(at.length - 2)} more`}`
    return visible(named)
  }
  return fact.note ? visible(firstOf(fact.note)) : 'No note yet.'
}
/** `4 rules · checked today 14:30`: what its contract is, and what the word beside it goes by. */
function goesBy({ fact, judged }: Line): string {
  const rules = many(fact?.contract.count ?? 0, 'rule')
  if (!judged?.tested) return rules
  return `${rules} · ${judged.tested.by === 'check' ? `checked ${timed(judged.tested.at)}` : 'tested as written'}`
}
</script>

<template>
  <section class="page">
    <div>
      <PageTitle>Lakes</PageTitle>
      <div class="muted">{{ says }}</div>
    </div>
    <EmptyState v-if="found && !own.length && !filtered" :title="`No lakes in ${name} yet`">
      <span v-if="fixed">{{ fixed }}.</span>
      <span v-else>A lake is a scope whose tables dataset writes: each write is a version, and an earlier one can be read again. Make one with
        <TypedCommand :command="`--tenant ${level} storage create NAME --kind lake`" />.</span>
    </EmptyState>
    <template v-if="lakes.length">
      <div class="row">
        <label class="field grow">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="text" type="search" aria-label="Find a table or a column" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Find a table or a column">
          <KeyHint act="filter" />
        </label>
        <div class="row tight" role="group" aria-label="Trust">
          <KeyButton v-for="[group, label] in SHOWS" :key="group" alike look="chip" :current="filters.show === group" @press="pick({ show: group })">{{ label }}<span class="count">{{ number(count(group)) }}</span></KeyButton>
        </div>
        <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear</KeyButton>
      </div>
      <p v-if="left" class="muted small" role="status">Asking about {{ many(left, 'more table') }}…</p>
      <section v-for="part in parts" :key="part.lake.alias" class="lake" :aria-label="visible(part.lake.alias)">
        <div class="row tight">
          <LevelDot :personal="part.lake.personal || level === 'personal'" said />
          <h2 class="mono">{{ visible(part.lake.alias) }}</h2>
          <span class="pill" :class="`class-${part.lake.classification}`">{{ part.lake.classification }}</span>
          <span v-if="part.lake.archived" class="pill is-quiet">archived</span>
          <span class="muted small">{{ part.lake.problem ? 'its tables can’t be seen' : many(part.lake.tables.length, 'table') }}{{ part.lake.purpose ? ` · ${visible(part.lake.purpose)}` : '' }}</span>
        </div>
        <div v-if="part.rows.length" class="scroll">
          <table class="lake-tables" :aria-label="`Tables of ${visible(part.lake.alias)}`">
            <thead><tr><th scope="col">Table</th><th scope="col">Trust</th><th scope="col">Last written</th><th scope="col" class="amount">Rows</th><th scope="col"><span class="hidden">Artifact</span></th></tr></thead>
            <tbody>
              <tr v-for="line in part.rows" :key="line.table" :data-row="line.table">
                <td>
                  <RouterLink class="mono strong" :to="pageIn(level, 'lakes', line.table)">{{ visible(line.table) }}</RouterLink>
                  <div class="muted small clamped"><SaidWords v-if="line.fact?.problem && !line.at.length" :text="line.fact.problem.message" /><template v-else>{{ under(line) }}</template></div>
                </td>
                <td>
                  <TrustPill v-if="line.judged" :trust="line.judged.trust" /><span v-else class="muted">…</span>
                  <div v-if="line.fact?.contract.count" class="muted small"><TimedWords :text="goesBy(line)" /></div>
                </td>
                <td>
                  <template v-if="line.fact && !line.fact.problem">
                    <TimeOf :at="line.fact.at" />
                    <div class="muted small">{{ writer(line.fact, line.judged?.lastWrite) }}</div>
                  </template>
                  <span v-else class="muted">–</span>
                </td>
                <td class="amount">{{ line.fact?.rows == null ? '–' : number(line.fact.rows) }}</td>
                <td><RouterLink v-if="line.artifact" class="small" :to="pageIn(level, 'artifacts', line.artifact)" :aria-label="`The artifact of ${visible(line.table)}`">artifact</RouterLink></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="part.lake.problem" class="stack">
          <b>Its folder isn’t there</b>
          <ErrorBox :issue="part.lake.problem" />
        </div>
        <EmptyState v-else-if="!part.lake.personal" :title="`No tables in ${visible(part.lake.alias)} yet`">
          <span>The first write makes a table. Write one from a notebook, or let a pipeline do it:</span>
          <code>s.dataset.write("{{ visible(part.lake.alias) }}.my_table", value=rows)</code>
        </EmptyState>
        <p v-else class="muted small">No tables yet. Its first table is written in Personal.</p>
        <div v-if="part.found > part.rows.length" class="row">
          <KeyButton alike @press="further(part)">More tables of {{ visible(bare(part.lake.alias)) }}</KeyButton>
          <span class="muted small" data-rest>{{ number(part.rows.length) }} of {{ number(part.found) }} shown</span>
        </div>
      </section>
      <EmptyState v-if="!parts.length" title="No tables match these filters">
        <span>{{ left ? 'Some are still asked about.' : `Clear them to see all ${number(all.length)}.` }}</span>
      </EmptyState>
      <p v-if="found?.more" class="small"><b>{{ many(found.more, 'more table') }} are not on this page:</b> <TypedCommand :command="`--tenant ${level} dataset tables --lake NAME`" /> lists a lake’s.</p>
    </template>
    <p v-else-if="!found && !failure" class="muted">Asking for the lakes of {{ name }}…</p>
    <p class="muted small">
      <template v-if="own.length && !fixed">Make a lake with <TypedCommand :command="`--tenant ${level} storage create NAME --kind lake`" />. </template>Only dataset writes a lake’s tables. Reading this page records no run.
    </p>
  </section>
</template>
