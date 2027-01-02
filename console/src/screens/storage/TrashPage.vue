<script setup lang="ts">
// Screen 33, Trash: what is in the level's trash, and for how many days still. An entry is put back
// where it was, or beside what has its name by now. The trash is emptied by hand, after a question
// that says by name what goes.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { type Failure, failureOf, get, inLevel } from '../../api'
import { useOneAtATime } from '../../changes'
import ChoiceRow from '../../components/ChoiceRow.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import TimeOf from '../../components/TimeOf.vue'
import { useFilters } from '../../filters'
import { useFilterKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { useSortedList } from '../../list'
import { attempt, awayFrom, changed, nextAct, partly, tellFailure, tellNotDone } from '../../notices'
import { goOn } from '../../rows'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { takenBack } from '../../undos'
import { useKept } from '../../visits'
import { openNamed } from '../artifacts/address'
import { useLook } from './doctor'
import EmptyTrash from './EmptyTrash.vue'
import NotBack from './NotBack.vue'
import { touch, useScopes } from './scopes'
import type { Emptying, Help, TrashEntry, TrashFound } from './shapes'
import StorageHead from './StorageHead.vue'
import { type Back, counted, days, empty, type Gone, nameOf, partsOf, putBack, sizeOf } from './trash'

const props = defineProps<{ level: string }>()
const { level } = props // the page is made anew for each
const router = useRouter()
const name = computed(() => visible(labelOf(level)))
const shut = computed(() => notActive(level))
const storage = useScopes(level)
const doctor = useLook(level)

const { filters, filtered, clear, one, typing } = useFilters(['which'] as const, ['text'])
const text = typing('text')
const which = one('which')
const textBox = useTemplateRef('textBox')
useFilterKey(() => textBox.value)

const found = shallowRef<TrashFound | null>(null)
useKept('trash', found)
const { rows, more, failure, loading, loadingMore, full, loadMore, now } = useSortedList<TrashEntry, typeof filters.value>({
  question: () => filters.value,
  ask: async ({ text, which }, limit, signal) => {
    found.value = await get<TrashFound>(inLevel(level, 'storage', 'trash'), { text, which, limit }, signal)
    return { rows: found.value.trash, more: found.value.more }
  },
  every: () => 10_000,
})
const kept = computed(() => days(found.value?.trash_days ?? 0))
const said = computed(() => {
  const { entries, bytes, past } = found.value ?? { entries: 0, bytes: 0, past: 0 }
  return `${counted(entries)}, ${humanSize(bytes)}. ${past ? `${past.toLocaleString('en-US')} ${past === 1 ? 'is' : 'are'}` : 'None is'} past ${kept.value}${past ? '' : ' yet'}.`
})
const choices = computed(() => {
  const counts = found.value?.counts
  return [
    { value: '', label: 'All', count: counts?.all }, { value: 'past', label: `Past ${kept.value}`, count: counts?.past },
    { value: 'kept', label: 'Still kept', count: counts?.kept },
  ]
})

const ofThese = computed(() => found.value?.counts[which.value === 'past' || which.value === 'kept' ? which.value : 'all'] ?? 0)

/** Show what there is after a change, or its Undo: here, and in the line above the tabs. */
async function again(): Promise<void> {
  touch()
  await now()
}
const { alone, aloneOf, making, makingOf } = useOneAtATime()
const table = useTemplateRef('table')
const heading = useTemplateRef('heading')
/** The focus goes on to the Restore of the entry `at` this place, or of one before it. */
async function focusOn(at: number): Promise<void> {
  await nextTick()
  const left = [...table.value?.querySelectorAll<HTMLElement>('tr.trash-entry') ?? []].slice(0, at + 1).reverse()
  goOn(left.map((row) => row.querySelector('button')).find(Boolean) ?? heading.value)
}

/** An entry that was not put back, and what helps. */
const asked = shallowRef<{ entry: TrashEntry; why: Failure; help: Help } | null>(null)
const GONE = 'TRASH_NOT_FOUND' // it was restored or emptied meanwhile
const NO_HELP: Help = { free: null, scope_trash_id: null }
const placeOf = (entry: TrashEntry) => rows.value.findIndex(({ trash_id }) => trash_id === entry.trash_id)

async function restore(entry: TrashEntry, as?: string): Promise<void> {
  const { back } = entry
  if (!back) return
  const other = as === partsOf(entry.name)[1] ? undefined : as // what had its name may have gone since
  const was = asked.value
  await aloneOf(entry.trash_id, async () => {
    const at = placeOf(entry)
    const why = await returned(back, entry.trash_id, other)
    if (why?.code === GONE) tellFailure(why)
    else if (why) return refuse(entry, why, was)
    answered(was)
    await again()
    await focusOn(at)
  })
}
/** Two rows may have been pressed: what `was` asked then is answered, and what the other one asks since is not. */
function answered(was: typeof asked.value): void {
  if (asked.value === was) asked.value = null
}
/** Its scope goes back first, and then the focus to the entry: it can be restored now. */
async function restoreScope({ entry, help }: { entry: TrashEntry; help: Help }): Promise<void> {
  const was = asked.value
  await aloneOf(help.scope_trash_id ?? '', async () => {
    const why = await returned('storage.restore', help.scope_trash_id ?? '')
    if (why) tellFailure(why)
    if (why && why.code !== GONE) return
    answered(was)
    await again()
    await focusOn(placeOf(entry))
  })
}
/** Put one back and say so; why not, when it was refused. */
async function returned(operation: string, trash_id: string, as?: string): Promise<Failure | null> {
  let why: Failure | null = null
  let answer: Awaited<ReturnType<typeof putBack>> | undefined
  await attempt(async () => (answer = await putBack(level, operation, trash_id, as)), (failure) => { why = failure })
  if (answer) {
    const { back, note } = answer
    const what = `${back.path || back.table ? '' : 'The scope '}${visible(nameOf(back))}`
    changed(`${what} is back ${as === undefined ? 'where it was' : 'under its new name'} (${operation}).`, takenBack(level, answer, again), {
      hint: note && `${note.charAt(0).toUpperCase()}${visible(note.slice(1))}.`, act: nextAct('Open it', () => open(back)),
    })
  }
  return why
}
/** The page of what came back: a scope's, at the folder it is in, or the table's. */
function open({ scope, path, table }: Back): unknown {
  if (table) return router.push(openNamed(level, 'lake_table', table))
  const [folder] = partsOf(path ?? '')
  return router.push({ path: pageIn(level, 'storage', 'scopes', scope), query: folder ? { dir: folder.slice(0, -1) } : {} })
}
async function refuse(entry: TrashEntry, why: Failure, was: typeof asked.value): Promise<void> {
  if (asked.value !== was) return tellNotDone(level, why, visible(entry.name), 'restored') // the other row asks already
  let help = NO_HELP
  try {
    help = await get<Help>(inLevel(level, 'storage', 'trash', entry.trash_id, 'place'))
  } catch { /* why it was refused says what to do, too */ }
  asked.value = { entry, why, help }
}
async function leave(): Promise<void> {
  const at = asked.value ? placeOf(asked.value.entry) : 0
  asked.value = null
  await focusOn(at)
}

const question = shallowRef<Emptying | null>(null)
const emptying = ref(false)
async function ask(): Promise<void> {
  asked.value = null
  try {
    question.value = await get<Emptying>(inLevel(level, 'storage', 'trash', 'emptying'))
  } catch (error) {
    tellFailure(failureOf(error))
  }
}
function say(gone: Gone): void {
  const { entries, bytes, stopped } = gone
  const what = `Emptied the trash of ${counted(entries)}, ${humanSize(bytes)}`
  if (stopped) partly(level, `${what}, and stopped there (storage.gc).`, [stopped], takenBack(level, gone))
  else if (entries) changed(`${what} (storage.gc).`, takenBack(level, gone))
  else changed('Nothing was deleted: what was to go is not in the trash any more (storage.gc).', undefined, { on: awayFrom(level, 'nothing was deleted from the trash.') })
}
async function emptyIt(much: 'past' | 'all'): Promise<void> {
  const going = question.value
  question.value = null
  if (!going) return
  await alone(async () => {
    emptying.value = true
    let gone: Gone | undefined
    await attempt(async () => (gone = await empty(level, much, going)))
    emptying.value = false
    if (gone) say(gone)
    await again()
    await focusOn(-1)
  })
}
</script>

<template>
  <section class="page">
    <StorageHead ref="heading" :level="level" :storage="storage" :doctor="doctor" />
    <EmptyTrash v-if="question" :level="level" :of="question" @keep="question = null" @empty="emptyIt" />
    <template v-if="found?.entries">
      <div class="row">
        <p class="grow">{{ said }} An entry is kept for {{ kept }} at least. toft empties nothing by itself.</p>
        <KeyButton alike look="danger" :unavailable="shut ?? (emptying ? 'It is being emptied' : making)" @press="ask">{{ emptying ? 'Emptying…' : 'Empty the trash…' }}</KeyButton>
      </div>
      <div class="row">
        <label class="field grow">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="text" type="search" aria-label="Filter by name or kind" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Filter by name or kind">
          <KeyHint act="filter" />
        </label>
        <ChoiceRow v-model="which" name="Which entries" act="when" :choices="choices" chips />
        <KeyButton v-if="filtered" act="clearFilters" @press="clear">Clear</KeyButton>
      </div>
      <div v-if="rows.length" class="scroll">
        <table ref="table" class="trash-list" aria-label="What is in the trash, the oldest first">
          <thead>
            <tr><th v-for="head in ['Name', 'Kind', 'Size', 'Trashed', 'Days left']" :key="head" scope="col">{{ head }}</th><th scope="col"><span class="hidden">Action</span></th></tr>
          </thead>
          <tbody>
            <template v-for="entry in rows" :key="entry.trash_id">
              <tr class="trash-entry" :data-row="entry.trash_id">
                <td class="mono"><span class="muted">{{ visible(partsOf(entry.name)[0]) }}</span>{{ visible(partsOf(entry.name)[1]) }}</td>
                <td>{{ entry.kind }}</td>
                <td>{{ sizeOf(entry) }}</td>
                <td class="muted"><TimeOf :at="entry.deleted_at" /></td>
                <td><span v-if="entry.days_left" :class="{ strong: entry.days_left === 1 }">{{ days(entry.days_left) }}</span><span v-else class="pill is-partial">past its {{ kept }}</span></td>
                <td>
                  <div v-if="!entry.back" class="muted small" title="It belongs to a module, and only that module brings it back.">a module’s own</div>
                  <div v-else-if="!shut" class="row ends">
                    <KeyButton alike small :unavailable="makingOf(entry.trash_id)" @press="restore(entry)">Restore<span class="hidden">{{ ` ${visible(entry.name)}` }}</span></KeyButton>
                  </div>
                </td>
              </tr>
              <tr v-if="asked?.entry.trash_id === entry.trash_id" class="trash-refused">
                <td colspan="6">
                  <NotBack :why="asked.why" :help="asked.help" :waits="makingOf(entry.trash_id) ?? makingOf(asked.help.scope_trash_id ?? '')" @as="(as) => restore(entry, as)" @first="restoreScope(asked)" @leave="leave" />
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <EmptyState v-else-if="!loading && !failure" title="Nothing in the trash matches">
        <span>Try part of a name, or a kind: file, folder, link, scope, lake table.</span>
      </EmptyState>
      <div v-if="more" class="row">
        <KeyButton v-if="!full" act="showMore" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">More entries</KeyButton>
        <span class="muted small" data-rest>{{ rows.length.toLocaleString('en-US') }} of {{ ofThese.toLocaleString('en-US') }} shown{{ full ? ': filter by a name to find the others' : '' }}</span>
      </div>
    </template>
    <EmptyState v-else-if="found" title="Nothing is in the trash">
      <span>What is deleted on this screen, or with <code>toft storage trash</code>, waits here for {{ kept }} at least. It can be restored until the trash is emptied.</span>
    </EmptyState>
    <p v-else-if="!failure" class="muted">Asking for the trash of {{ name }}…</p>
    <p class="muted small">Files of the Library and documents have a trash of their own, on their own screens: they wait there for 30 days.</p>
  </section>
</template>
