<script setup lang="ts">
// Screen 15: what of a level waits to be put in order, each thing for one reason: it was captured and not
// sorted, it has an open question, or nobody looked at it for a while. The arrows walk all of them. What is
// done is done to the row with the focus, and once that is in order the next one has it.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import { useAsked } from '../../behind'
import { useChanges } from '../../changes'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import PageTitle from '../../components/PageTitle.vue'
import { useFilters } from '../../filters'
import { focusFrom, focusIfLost, isNobodys } from '../../focus'
import { focusedNow, useKey } from '../../keys'
import { labelOf, notActive } from '../../levels'
import { usePoll } from '../../poll'
import { goOn, inRow, rowOf, toRow } from '../../rows'
import { many, number, visible } from '../../text'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import type { Capture, Sorted } from '../inbox/shapes'
import SortCard from '../inbox/SortCard.vue'
import { asked, filed, type Pick, pickOf, usePicks } from '../inbox/sorting'
import UsedFirst from '../pipelines/UsedFirst.vue'
import { useUnlessUsed } from '../pipelines/uses'
import { useBeside } from './beside'
import PersonalsQueue from './PersonalsQueue.vue'
import { archived, groupsOf, type Row, rowsOf, stillRight, ticked } from './queue'
import ReviewRow from './ReviewRow.vue'
import type { Found, Question, SaidRight, Ticked } from './shapes'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const fixed = computed(() => notActive(props.level))

const { clear, one } = useFilters(['why'])
const why = one('why')
const found = shallowRef<Found | null>(null)
useKept('review-queue', found)
const list = useTemplateRef('list')
const head = useTemplateRef('head')
const others = useTemplateRef<{ focus: () => void }>('others')
const { failure, now } = usePoll<Found>({
  ask: (signal) => get(inLevel(props.level, 'review-queue'), {}, signal),
  got: (answer) => {
    const isFirst = !found.value
    found.value = answer
    if (isFirst) void nextTick(begin)
  },
  every: () => 15_000,
})
useAsked({ behind: () => !found.value, failure: () => failure.value })
/** Its reader came to put things in order: the arrows walk from the first one at once, unless they are
 * elsewhere by then. */
function begin(): void {
  const first = list.value?.querySelector<HTMLElement>('a[href]')
  focusFrom(first)
  focusIfLost(first)
}

const all = computed(() => (found.value ? rowsOf(found.value) : []))
const rows = computed(() => all.value.filter((row) => !why.value || row.why === why.value))
const count = (of?: string) => Object.entries(found.value?.counts ?? {}).reduce((sum, [each, n]) => sum + (!of || each === of ? n : 0), 0)
const groups = computed(() => groupsOf(found.value?.days ?? 0).map((group) => ({
  ...group, count: count(group.why), rows: rows.value.filter((row) => row.why === group.why),
})))
const chips = computed(() => [{ value: '', label: 'All', count: count() }, ...groups.value.map((group) => ({ value: group.why, label: group.chip, count: group.count }))])
const rowNamed = (id: string) => rows.value.find((row) => row.id === id)

// -- the row that its reader is at, and the page beside the list
const { pressed, moved } = useBeside(() => props.level, (id) => {
  const row = rowNamed(id)
  return row ? openIn(props.level, { id: row.id, type: row.type, name: row.name, kind: row.kind, status: 'active' }) : null
})
const inQuestion = ref(false)
function came(event: FocusEvent): void {
  const at = event.target as HTMLElement
  inQuestion.value = at.matches('[data-question]')
  const id = rowOf(at)?.dataset.row
  if (id) moved(id)
}
const linkIn = (row: Element | null) => row?.querySelector<HTMLElement>('a[href]')
useKey(() => (inQuestion.value ? 'cancel' : undefined), () => linkIn(rowOf(focusedNow()))?.focus(), { does: () => 'Back to the row' })

// -- what is done to one
const { changeOf, makingOf } = useChanges(() => props.level, now)
const { asking, looking, unlessUsed } = useUnlessUsed(() => props.level)
let went = '' // the row that the last change took away
async function make<Answer extends object>(row: Row, path: string[], body: object, says: string | ((answer: Answer) => string)): Promise<boolean> {
  if (!await changeOf<Answer>(row.id, path, body, says)) return false
  await nextTick()
  went = rowNamed(row.id) ? '' : row.id
  if (!rows.value.length) goOn(others.value ?? head.value)
  return true
}
const archive = (row: Row) => unlessUsed(row, 'Archive it', () => make(row, ['artifacts', row.id, 'status'], { status: 'archived' }, archived(row)))
const right = (row: Row) => make<SaidRight>(row, ['review-queue', 'still-right'], { thing: row.id }, stillRight)
/** Tick a question, and go to the one after it: the next row has the focus only when none is left. */
async function tick(row: Row, { key }: Question): Promise<void> {
  if (row.why !== 'questions') return
  const keys = row.asks.questions.map((question) => question.key)
  const here = keys.indexOf(key)
  if (!await make<Ticked>(row, ['review-queue', 'tick'], { doc: row.id, key }, ticked)) return
  const after = rowNamed(row.id)
  const left = after?.why === 'questions' ? after.asks.questions : []
  // by its place when no key is that one's any more: a tick can change that where two say the same
  const next = left.find((one) => one.key === (keys[here + 1] ?? keys[here - 1])) ?? left[Math.min(here, left.length - 1)]
  if (next) goOn(list.value?.querySelector<HTMLElement>(`[data-row="${CSS.escape(row.id)}"] [data-question="${CSS.escape(next.key)}"]`))
}
/** One that an Undo brought back is the one its reader is at again. */
watch(rows, (after, before) => {
  if (!went || before.some(({ id }) => id === went) || !after.some(({ id }) => id === went)) return
  const back = went
  went = ''
  if (isNobodys() || list.value?.contains(document.activeElement)) void toRow(list.value, back)
}, { flush: 'post' })

// -- the form that files a capture
const sorting = ref<string | null>(null)
/** What was picked for each, until it is filed: also while another one's form is open. */
const picks = usePicks(props.level)
watch(rows, () => { if (sorting.value && !rowNamed(sorting.value)) sorting.value = null })
const pickFor = (one: Capture): Pick => picks.value.get(one.id) ?? pickOf(one)
const pick = (one: Capture, picked: Pick) => { picks.value = new Map(picks.value).set(one.id, picked) }
async function openForm(row: Row): Promise<void> {
  sorting.value = row.id
  await nextTick()
  const form = list.value?.querySelector('.sort-card')
  ;(form?.querySelector<HTMLElement>('input:checked') ?? form?.querySelector<HTMLElement>('input, button'))?.focus()
}
async function closeForm(row: Row): Promise<void> {
  sorting.value = null
  await toRow(list.value, row.id)
}
async function file(row: Row): Promise<void> {
  if (row.why !== 'unsorted') return
  const picked = pickFor(row.capture)
  if (await make<Sorted>(row, ['inbox', 'sort'], { captures: [row.id], ...asked(picked) }, (answer) => filed(answer, picked.about))) {
    const left = new Map(picks.value)
    left.delete(row.id)
    picks.value = left
  }
}
/** Whether the form's key is for the row `id`: not while its reader is at another one. */
const isAt = (id: string) => {
  const at = rowOf(focusedNow())
  return !at || at.dataset.row === id
}
const putAway = inRow('remove')
useKey(() => 'remove', putAway.press, putAway)

const line = computed(() => {
  if (!count()) return 'Nothing to put in order.'
  return `${many(count(), 'artifact')} in ${name.value}${fixed.value ? ', left as they were.' : ' to put in order.'}`
})
</script>

<template>
  <section class="page review">
    <div>
      <PageTitle ref="head" tabindex="-1">Review queue</PageTitle>
      <div class="row tight muted">
        <span role="status">{{ found ? line : `Asking what waits in ${name}…` }}</span>
        <PersonalsQueue v-if="level !== 'personal' && count()" />
      </div>
    </div>
    <div v-if="fixed" class="personal-note">{{ fixed }}</div>
    <EmptyState v-if="found && !count()" :title="`Nothing to review in ${name}`">
      <span>What you capture and do not sort shows here, and so do documents with an open question, and whatever nobody has changed for {{ many(found.days, 'day') }}.</span>
      <PersonalsQueue v-if="level !== 'personal'" />
    </EmptyState>
    <template v-else-if="found">
      <div class="row">
        <ChoiceRow v-model="why" name="Why it is here" act="type" :choices="chips" chips />
        <div class="row small muted review-keys">
          <span class="row tight"><KeyHint keys="ArrowUp" said /><KeyHint keys="ArrowDown" said /> between rows</span>
          <span v-if="!fixed" class="row tight"><KeyHint keys="Space" said /> puts it in order</span>
          <span class="row tight"><KeyHint act="open" said /> opens it, <KeyHint act="openBeside" said /> beside the list</span>
          <span v-if="!fixed" class="row tight"><KeyHint act="remove" said /> archives it</span>
        </div>
      </div>
      <EmptyState v-if="!rows.length" title="None of this sort is left">
        <KeyButton ref="others" act="clearFilters" @press="clear">Show all {{ number(count()) }}</KeyButton>
      </EmptyState>
      <div ref="list" class="to-review" @keydown="pressed" @focusin="came" @focusout="inQuestion = false">
        <section v-for="group in groups.filter((each) => each.rows.length)" :key="group.why" class="stack tight" :aria-label="group.name">
          <div class="row"><h2>{{ group.name }}</h2><span class="muted">{{ number(group.count) }} · {{ group.note }}</span></div>
          <ul>
            <ReviewRow
              v-for="row in group.rows" :key="row.id" :level="level" :row="row" :fixed="fixed" :making="makingOf(row.id) ?? looking" :open="sorting === row.id"
              @sort="openForm(row)" @use="file(row)" @right="right(row)" @tick="tick(row, $event)"
            >
              <template #end>
                <KeyButton in-row="remove" small :unavailable="fixed ?? makingOf(row.id) ?? looking" @press="archive(row)">Archive<span class="hidden">{{ ` ${visible(row.name)}` }}</span></KeyButton>
              </template>
              <SortCard
                v-if="sorting === row.id && row.why === 'unsorted'" :model-value="pickFor(row.capture)" :level="level" :captures="[row.capture]" :several="false" place="" :kinds="found.kinds"
                :fixed="fixed" :making="makingOf(row.id)" :said="null" :in-row="() => isAt(row.id)" @update:model-value="pick(row.capture, $event)" @file="file(row)" @skip="closeForm(row)"
              />
            </ReviewRow>
          </ul>
          <p v-if="group.count > group.rows.length" class="muted small" data-rest>These are {{ group.rows.length }} of {{ number(group.count) }}. The others show once some of these are in order.</p>
        </section>
      </div>
    </template>
    <UsedFirst v-model="asking" />
  </section>
</template>
