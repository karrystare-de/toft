<script setup lang="ts">
// Screen 26: everything toft can do, the presets to run, and what ran lately. A module, a subject
// or a word opens a table of what is found; an operation's form is a page of its own. Under either, the
// zips of kits that toft still has.
import { computed, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import ChoiceRow, { type Choice } from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import MarkedText from '../../components/MarkedText.vue'
import PageTitle from '../../components/PageTitle.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { copyText } from '../../copy'
import { useFilters } from '../../filters'
import { followLost } from '../../focus'
import { focusedNow, useFilterKey, useKey } from '../../keys'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { marked, wordsOf } from '../../marks'
import { attempt, NAMES_NOTHING, tell } from '../../notices'
import { inRow, rowOf } from '../../rows'
import { visible } from '../../text'
import { useKept } from '../../visits'
import { PLACES } from '../search/form'
import SafetyPill from '../search/SafetyPill.vue'
import SafetySign from './SafetySign.vue'
import { ABOUT, ALONE, grouped, groupOf, labelOfGroup, screenFor } from './groups'
import PresetCards from './PresetCards.vue'
import KeptZips from './KeptZips.vue'
import RowMenu from './RowMenu.vue'
import { callOf, DOES_IT, isAlone, isKit, matching, shortOf, type Tool, useTools } from './tools'
import UsedLately from './UsedLately.vue'
import { asLast, getZip, wantSizes } from './zips'

const props = defineProps<{ level: string }>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const { tools, failure } = useTools(() => props.level)

const { filters, pick, one, typing } = useFilters(['of', 'about', 'does'], ['text'])
const [about, does] = [one('about'), one('does')]
const text = typing('text')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)
const words = computed(() => wordsOf(text.value))
const front = computed(() => !words.value.length && !filters.value.of && !filters.value.about)
function clear(): void {
  text.value = ''
  void pick({ of: '', about: '', text: '' })
  textBox.value?.focus({ preventScroll: true }) // the button that did it is gone
}

const all = computed(() => tools.value ?? [])
const kits = computed(() => all.value.filter(isKit).length)
const allowed = computed(() => all.value.filter(DOES_IT[filters.value.does] ?? (() => true)))
const SAFETY = computed((): Choice[] => [
  { value: '', label: 'All', count: all.value.length },
  { value: 'reads', label: 'Keep your data', count: all.value.filter((tool) => DOES_IT.reads?.(tool)).length },
  { value: 'changes', label: 'Change things', count: all.value.filter((tool) => DOES_IT.changes?.(tool)).length },
])
const FEW = 36 // kits without a form that the list names; the rest are a press away
const groups = computed(() => grouped(allowed.value).map((group) => ({ ...group, named: group.id === ALONE ? group.tools.slice(0, FEW) : group.tools })))

const hits = computed(() => matching(allowed.value.filter((tool) => !filters.value.of || groupOf(tool) === filters.value.of), words.value))
const isAbout = (tool: Tool, subject: string) => !!tool.kit?.tags.includes(subject)
const rows = computed(() => (filters.value.about ? hits.value.filter((tool) => isAbout(tool, filters.value.about)) : hits.value))
const SUBJECTS = 14
const subjects = computed((): Choice[] => {
  const by = new Map<string, number>()
  for (const { kit } of hits.value) for (const tag of kit?.tags ?? []) by.set(tag, (by.get(tag) ?? 0) + 1)
  const most = [...by].filter(([tag]) => tag !== 'utility').sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, SUBJECTS)
  const picked = filters.value.about
  if (picked && !most.some(([tag]) => tag === picked)) most.push([picked, by.get(picked) ?? 0])
  return most.length ? [{ value: '', label: 'All', count: hits.value.length }, ...most.map(([value, count]) => ({ value, label: value, count }))] : []
})
const PAGE = 60
const most = shallowRef(PAGE)
useKept('most', most)
watch([text, filters], () => { most.value = PAGE })
const table = useTemplateRef('table')
followLost(most, () => table.value?.querySelectorAll<HTMLElement>('tbody a')[most.value - PAGE]) // the button goes with the last rows
const title = computed(() => {
  if (words.value.length) return `${rows.value.length} ${rows.value.length === 1 ? 'match' : 'matches'}`
  return filters.value.of ? visible(labelOfGroup(filters.value.of)) : 'All kits'
})
const said = computed(() => {
  const within = filters.value.of ? ` in ${visible(labelOfGroup(filters.value.of))}` : ''
  if (words.value.length) return `for “${visible(text.value.trim())}”${within}${rows.value.length ? '. Enter opens the first.' : '.'}`
  return [rows.value.length, ABOUT[filters.value.of]?.about].filter((part) => part !== undefined).join(' · ')
})
const screen = computed(() => screenFor(filters.value.of))
const to = (tool: Tool) => pageIn(props.level, 'commands', tool.name)
async function openFirst(): Promise<void> {
  const [first] = rows.value
  if (!words.value.length || !first) return
  await pick({ text: text.value.trim() }, filters.value.text ? 'replace' : 'push') // for Back, however soon Enter came
  await router.push(to(first))
}
/** The tool whose line has the focus: its keys do what its menu does. */
const focusedTool = (): Tool | undefined => {
  const row = rowOf(focusedNow())
  return row && table.value?.contains(row) ? rows.value.find(({ name }) => name === row.dataset.row) : undefined
}
const open = (tool: Tool) => router.push(to(tool))
const ONLY_KITS = { hint: 'Only a kit runs without toft.' }
function get(tool: Tool | undefined): void {
  if (!tool) return
  if (!isKit(tool)) return tell(`${visible(tool.name)} is no kit.`, { ...ONLY_KITS, on: NAMES_NOTHING })
  void getZip(props.level, asLast(shortOf(tool)), () => open(tool))
}
function pickSize(tool: Tool): void {
  wantSizes(props.level, shortOf(tool))
  void open(tool)
}
async function copyCall(tool: Tool | undefined): Promise<void> {
  const call = tool && callOf(props.level, tool)
  if (call && await attempt(() => copyText(call, 'it', `Here it is, to select: ${call}`, null))) tell(`Copied: ${call}`, { hint: 'What it takes comes after it: --help says that.', on: NAMES_NOTHING })
}
useKey(() => (front.value ? undefined : 'getZip'), () => get(focusedTool()), {
  enabled: () => !!focusedTool(), refuse: () => { tell('Stand on a kit first.', { hint: 'Only a kit runs without toft.' }); return true }, spare: true,
  does: () => 'Get the kit of a line as a zip, as the last one',
})
useKey(() => (front.value ? undefined : 'copyCall'), () => void copyCall(focusedTool()), { enabled: () => !!focusedTool(), does: () => 'Copy how the tool of a line is called' })
/** The one that has its menu open. */
const menuOf = ref<string | null>(null)
function closeMenu(back: boolean): void {
  const its = table.value?.querySelector<HTMLElement>('[aria-expanded=true]')
  menuOf.value = null
  if (back) its?.focus()
}
const more = inRow('menu')
useKey(() => (front.value ? undefined : 'menu'), more.press, more)
const moduleAt = (id: string) => withQuery(pageIn(props.level, 'tools'), { of: id, ...(filters.value.does ? { does: filters.value.does } : {}) })
</script>

<template>
  <section class="page">
    <div>
      <PageTitle>Tools</PageTitle>
      <div v-if="tools" class="muted">{{ all.length - kits }} operations and {{ kits }} kits. Each run is recorded in {{ name }}.</div>
    </div>
    <p v-if="notActive(level)" class="none">{{ notActive(level) }}. What only reads runs all the same.</p>
    <div class="row">
      <label class="field tool-search">
        <ShapeIcon shape="search" />
        <input
          ref="textBox" v-model="text" type="search" aria-label="Find an operation or a kit" maxlength="200" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="Find: csv, duplicates, kafka…"
          @keydown.enter="openFirst"
        >
        <KeyHint act="filter" />
      </label>
      <ChoiceRow v-if="tools" v-model="does" name="Safety" act="safety" :choices="SAFETY" chips />
    </div>
    <template v-if="front">
      <PresetCards :level="level" />
      <UsedLately v-if="tools" :level="level" :tools="tools" />
      <template v-if="tools">
        <div class="row">
          <h2>Everything toft can do</h2>
          <span class="muted small"><ShapeIcon shape="pen" class="changing" /> changes things, no sign: keeps your data as it is. What <span class="twice">asks twice</span> says so.</span>
        </div>
        <div class="card tool-groups">
          <section v-for="group in groups" :key="group.id" :data-row="group.id" :aria-label="visible(group.label)">
            <div>
              <RouterLink class="strong" :to="moduleAt(group.id)">{{ visible(group.label) }} <span class="count">{{ group.tools.length }}</span></RouterLink>
              <div class="muted small">{{ group.about }}</div>
            </div>
            <ul>
              <li v-for="tool in group.named" :key="tool.name">
                <RouterLink class="mono" :to="to(tool)" :title="visible(tool.help)">{{ visible(shortOf(tool)) }}</RouterLink>{{ ' ' }}<SafetySign v-if="!isAlone(tool)" :of="tool" />
              </li>
              <li v-if="group.tools.length > group.named.length"><RouterLink :to="moduleAt(group.id)">and {{ group.tools.length - group.named.length }} more</RouterLink></li>
            </ul>
          </section>
        </div>
      </template>
    </template>
    <template v-else-if="tools">
      <div class="row">
        <KeyButton act="clearFilters" small @press="clear">All modules</KeyButton>
        <span role="status"><b>{{ title }}</b> <span class="muted">{{ said }}</span></span>
        <RouterLink v-if="screen && !words.length" :to="pageIn(level, ...screen.path)">Open {{ screen.label }}</RouterLink>
      </div>
      <ChoiceRow v-if="subjects.length" v-model="about" name="Subject" act="subject" :choices="subjects" chips named />
      <div v-if="rows.length" class="scroll">
        <table ref="table" class="tools" aria-label="Operations">
          <thead><tr><th scope="col">Name</th><th scope="col">What it does</th><th scope="col">Safety</th><th scope="col">Runs in</th><th scope="col"><span class="hidden">More</span></th></tr></thead>
          <tbody>
            <tr v-for="tool in rows.slice(0, most)" :key="tool.name" :data-row="tool.name">
              <td><RouterLink class="mono strong" :to="to(tool)"><MarkedText :pieces="marked(tool.name, words)" /></RouterLink></td>
              <td><MarkedText :pieces="marked(tool.help, words)" /></td>
              <td><span v-if="isAlone(tool)" class="pill is-quiet">no form yet</span><SafetyPill v-else :of="tool" /></td>
              <td>{{ isAlone(tool) ? 'uv, by hand' : PLACES[tool.in].in }}</td>
              <td class="pop">
                <KeyButton in-row="menu" small :label="`Menu of ${visible(tool.name)}`" :aria-expanded="menuOf === tool.name" @press="menuOf = menuOf === tool.name ? null : tool.name">⋯</KeyButton>
                <RowMenu v-if="menuOf === tool.name" :level="level" :tool="tool" @close="closeMenu" @open="open(tool)" @get="get(tool)" @sizes="pickSize(tool)" @copy="copyCall(tool)" />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="rows.length > most" class="row">
        <KeyButton act="showMore" @press="most += PAGE">Show {{ Math.min(PAGE, rows.length - most) }} more</KeyButton>
        <span class="muted small" data-rest>{{ most }} of {{ rows.length }} shown</span>
      </div>
      <EmptyState v-if="!rows.length" :title="words.length ? `Nothing toft has does “${visible(text.trim())}”${filters.of || filters.does || filters.about ? ' with these filters' : ''}` : 'Nothing here with these filters'">
        <span>Try the name of a file type or a system, or look through all modules.</span>
      </EmptyState>
    </template>
    <KeptZips v-if="kits" :level="level" />
    <p v-if="!tools && !failure" class="muted">Asking for the operations of {{ name }}…</p>
  </section>
</template>
