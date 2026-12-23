<script setup lang="ts">
// Screen 19: a level's lakes with their tables, and personal's read-only beside them. The names
// come at once, and what there is to say of each table after them, a part at a time. What is
// searched for is kept with the visit, in the page's memory, and never in the address.
import { computed, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import LevelDot from '../../components/LevelDot.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useFilters } from '../../filters'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { startedAt, wholeMoment } from '../../time'
import { useKept } from '../../visits'
import { useFacts, useLast } from './facts'
import type { Fact, Lake, Lakes } from './shapes'
import { type Group, groupOf, type Trust, trustIn } from './trust'
import TrustPill from './TrustPill.vue'
import { bare, firstOf, many, number, writer } from './words'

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
const { last } = useLast(() => props.level)

const { filters, pick } = useFilters(['show'] as const)
const SHOWS: [Group | '', string][] = [['', 'All'], ['look', 'Need a look'], ['kept', 'Contract kept'], ['none', 'No contract']]
const show = computed(() => filters.value.show)
/** What is searched for; `typed` is it once its reader pauses. */
const text = shallowRef('')
useKept('text', text)
const typed = ref(text.value)
let pause: number | undefined
watch(typed, (now) => {
  clearTimeout(pause)
  pause = window.setTimeout(() => { text.value = now.trim() }, 300)
})
onBeforeUnmount(() => clearTimeout(pause))
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())
function clear(): void {
  clearTimeout(pause)
  typed.value = text.value = ''
  if (show.value) void pick({ show: '' })
}

interface Line { table: string; artifact: string | null; fact: Fact | undefined; trust: Trust | null; group: Group | null; at: string[] }
const lines = computed(() => new Map(lakes.value.map((lake) => [lake.alias, lake.tables.map(({ table, artifact_id: artifact }): Line => {
  const fact = facts.value.get(table)
  const trust = fact ? trustIn(fact, last.value) : null
  return { table, artifact, fact, trust, group: trust && groupOf(trust, fact?.contract.count), at: [] }
})])))
const all = computed(() => [...lines.value.values()].flat())
const count = (group: Group | '') => (group ? all.value.filter((line) => line.group === group).length : all.value.length)

/** The line, with the columns that a search found when nothing else of it has the word; undefined
 * when it is no answer. */
function answering(line: Line): Line | undefined {
  if (show.value && line.group !== show.value) return undefined
  const word = text.value.toLowerCase()
  if (!word || `${line.table}\n${line.fact?.note ?? ''}`.toLowerCase().includes(word)) return line
  const at = line.fact?.columns.filter((column) => column.toLowerCase().includes(word)) ?? []
  return at.length ? { ...line, at } : undefined
}
const [FIRST, MORE] = [50, 200] // rows of a lake
const longer = ref<Record<string, number>>({})
const filtered = computed(() => !!(text.value || show.value))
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
  return fact.problem ? visible(fact.problem.message) : fact.note ? visible(firstOf(fact.note)) : 'No note yet.'
}
const writeOf = (line: Line) => last.value?.writes[line.table]
</script>

<template>
  <section class="page">
    <div>
      <h1>Lakes</h1>
      <div class="muted">{{ says }}</div>
    </div>
    <EmptyState v-if="found && !own.length && !filtered" :title="`No lakes in ${name} yet`">
      <span v-if="fixed">{{ fixed }}</span>
      <span v-else>A lake is a scope whose tables dataset writes: each write is a version, and an earlier one can be read again. Make one with
        <TypedCommand :command="`--tenant ${level} storage create NAME --kind lake`" />.</span>
    </EmptyState>
    <template v-if="lakes.length">
      <div class="row">
        <label class="field grow">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="typed" type="search" aria-label="Find a table or a column" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Find a table or a column">
          <KeyHint keys="Alt+Q" />
        </label>
        <div class="row tight" role="group" aria-label="Trust">
          <KeyButton v-for="[group, label] in SHOWS" :key="group" alike look="chip" :current="show === group" @press="pick({ show: group })">{{ label }}<span class="count">{{ number(count(group)) }}</span></KeyButton>
        </div>
        <KeyButton v-if="filtered" keys="Alt+X" @press="clear">Clear</KeyButton>
      </div>
      <p v-if="left" class="muted small" role="status">Asking about {{ many(left, 'more table') }}…</p>
      <section v-for="part in parts" :key="part.lake.alias" class="lake" :aria-label="visible(part.lake.alias)">
        <div class="row tight">
          <LevelDot :personal="part.lake.personal || level === 'personal'" :read-only="part.lake.personal" />
          <h2 class="mono">{{ visible(part.lake.alias) }}</h2>
          <span class="pill" :class="`class-${part.lake.classification}`">{{ part.lake.classification }}</span>
          <span v-if="part.lake.archived" class="pill is-quiet">archived</span>
          <span class="muted small">{{ many(part.lake.tables.length, 'table') }}{{ part.lake.purpose ? ` · ${visible(part.lake.purpose)}` : '' }}</span>
        </div>
        <div v-if="part.rows.length" class="scroll">
          <table class="lake-tables" :aria-label="`Tables of ${visible(part.lake.alias)}`">
            <thead><tr><th scope="col">Table</th><th scope="col">Trust</th><th scope="col">Last written</th><th scope="col" class="amount">Rows</th><th scope="col"><span class="hidden">Artifact</span></th></tr></thead>
            <tbody>
              <tr v-for="line in part.rows" :key="line.table">
                <td>
                  <RouterLink class="mono strong" :to="pageIn(level, 'lakes', line.table)">{{ visible(line.table) }}</RouterLink>
                  <div class="muted small clamped">{{ under(line) }}</div>
                </td>
                <td>
                  <TrustPill v-if="line.trust" :trust="line.trust" /><span v-else class="muted">…</span>
                  <div v-if="line.fact?.contract.count" class="muted small">{{ many(line.fact.contract.count, 'rule') }}</div>
                </td>
                <td>
                  <template v-if="line.fact && !line.fact.problem">
                    <span :title="wholeMoment(line.fact.at)">{{ startedAt(line.fact.at) }}</span>
                    <div class="muted small">{{ writer(line.fact, writeOf(line)) }}</div>
                  </template>
                  <span v-else class="muted">–</span>
                </td>
                <td class="amount">{{ line.fact?.rows == null ? '–' : number(line.fact.rows) }}</td>
                <td><RouterLink v-if="line.artifact" class="small" :to="pageIn(level, 'artifacts', line.artifact)" :aria-label="`The artifact of ${visible(line.table)}`">artifact</RouterLink></td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState v-else-if="!part.lake.personal" :title="`No tables in ${visible(part.lake.alias)} yet`">
          <span>The first write makes a table. Write one from a notebook, or let a pipeline do it:</span>
          <code>s.dataset.write("{{ visible(part.lake.alias) }}.my_table", rows)</code>
        </EmptyState>
        <p v-else class="muted small">No tables yet. Its first table is written in Personal.</p>
        <div v-if="part.found > part.rows.length" class="row">
          <KeyButton alike @press="further(part)">More tables of {{ visible(bare(part.lake.alias)) }}</KeyButton>
          <span class="muted small">{{ number(part.rows.length) }} of {{ number(part.found) }} shown</span>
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
