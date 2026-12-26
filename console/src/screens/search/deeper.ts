// What Ctrl+K and screen 4 look into beside what a thing is called and what a document says: the SQL of
// the saved queries, the tasks, and the columns of the lakes' tables (`search/sql`, `search/tasks` and
// `search/columns` in `screens/search.py`). Each is a question of its own, asked once the names are there:
// so these come as fast as if nothing else was looked for, and one that is slow or broken holds nobody up.
import { computed, onBeforeUnmount, ref, type ShallowRef, shallowRef, watch } from 'vue'
import { type Failure, failureOf, get, inLevel, type Issue, type Query, warningsOf } from '../../api'
import { marked, type Piece, piecesOf } from '../../marks'
import { usePoll } from '../../poll'
import { midnight, startedAt } from '../../time'
import { isToldBy, openIn, openNamed } from '../artifacts/address'
import type { Hit } from '../artifacts/shapes'
import { dueText, isClosed, lower, many, type Status } from '../tasks/tasks'

export const FROM = ['sql', 'tasks', 'columns'] as const
export type From = (typeof FROM)[number]
/** `type`: of all that it finds. `name`: of its lines. `what`: is looked into. */
export const SOURCES: Record<From, { type: string; name: string; what: string }> = {
  sql: { type: 'query', name: 'In the SQL of queries', what: 'the SQL of the queries' },
  tasks: { type: 'task', name: 'Tasks', what: 'the tasks' },
  columns: { type: 'lake_table', name: 'Tables with such a column', what: 'the tables’ columns' },
}
/** `id` is null for a table that toft did not write, and `updated_at` for every table. */
export interface DeepHit extends Omit<Hit, 'id' | 'updated_at'> {
  id: string | null
  updated_at: string | null
  /** The number of the line of its SQL that `snippet` is. */
  line?: number
  task?: { status: Status; due: string | null; late: boolean }
  /** The first of its columns that match, and how many more do. */
  columns?: { name: string; type: string }[]
  more_columns?: number
}
/** Of the tables, `left` are still to be looked into, `lost` can't be, and what is known is as of `at`. */
export interface Deep { artifacts: DeepHit[]; more: boolean; left?: number; lost?: number; at?: string | null }

/** What one of them said, `of` which question; '' for none. `warnings`: what it is without. */
export interface Told extends Deep { of: string; failure: Failure | null; warnings: Issue[] }
export const NOTHING: Told = { artifacts: [], more: false, of: '', failure: null, warnings: [] }
/** `text`, and the filters. */
export type Question = Query & { text: string; limit: number }

export const keyOf = ({ id, type, name }: Pick<DeepHit, 'id' | 'type' | 'name'>): string => id ?? `${type} ${name}`
/** What is known now, with the lines that were there where they are: more tables only come under them. */
function grown(before: readonly DeepHit[], now: readonly DeepHit[]): DeepHit[] {
  const all = new Map(now.map((hit) => [keyOf(hit), hit]))
  const kept = before.flatMap((hit) => all.get(keyOf(hit)) ?? [])
  const has = new Set(kept.map(keyOf))
  return [...kept, ...now.filter((hit) => !has.has(keyOf(hit)))]
}

const REST = 100 // ms between two looks at tables, each of which takes the server up to 300
const rest = (signal: AbortSignal) => new Promise<void>((done) => {
  const timer = window.setTimeout(done, REST)
  signal.addEventListener('abort', () => { clearTimeout(timer); done() }, { once: true })
})

/** Ask one of them for what `asked` gives, anew when that is another; null: for nothing. */
function useOne(from: From, level: () => string | null, asked: () => Question | Record<string, never> | null): ShallowRef<Told> {
  const told = shallowRef(NOTHING)
  const key = () => { const now = asked(); return now ? JSON.stringify(now) : '' }
  usePoll<Told>({
    ask: async (signal) => {
      const of = key()
      if (!of) return NOTHING
      const question = JSON.parse(of) as Query
      if (question.text) question.part = true
      let last: Told = { ...NOTHING, of }
      try {
        for (;;) {
          const { artifacts, ...more } = await get<Deep>(inLevel(level() ?? '', 'search', from), question, signal)
          const before = last
          last = { ...last, ...more, artifacts: grown(before.artifacts, artifacts), warnings: warningsOf(signal) }
          // as long as each look gets further
          if (!last.left || last.left === before.left || signal.aborted) return last
          told.value = last
          await rest(signal)
          if (signal.aborted) return last
        }
      } catch (error) {
        return { ...last, left: 0, failure: failureOf(error) }
      }
    },
    got: (answer) => { told.value = answer },
    every: () => null,
    key,
    own: 'all',
  })
  return told
}

/** Ask all three what `asked` says. `ahead`: whether to look into the tables while nothing is asked, so
 * that they are known by the time something is. */
export function useDeeper(level: () => string | null, asked: () => Question | null, ahead: () => boolean = () => false) {
  const of = computed(() => { const now = asked(); return now ? JSON.stringify(now) : '' })
  const told: Record<From, ShallowRef<Told>> = {
    sql: useOne('sql', level, asked),
    tasks: useOne('tasks', level, asked),
    columns: useOne('columns', level, () => asked() ?? (ahead() ? {} : null)),
  }
  /** Whether it said something of what is asked now, and whether that is all. */
  const isThere = (from: From) => !!of.value && told[from].value.of === of.value
  const isWhole = (from: From) => isThere(from) && !told[from].value.left
  /** What can't be looked into, or not whole, and why: the words that were typed are never in it. */
  const failures = computed<Issue[]>(() => FROM.flatMap((from) => {
    const { failure, warnings } = told[from].value
    if (!isThere(from)) return []
    return [...warnings, ...(failure ? [{ code: failure.code, message: `${SOURCES[from].what} can’t be looked into: ${failure.message}`, hint: failure.hint }] : [])]
  }))
  return { of, told, isThere, isWhole, failures }
}
export type Deeper = ReturnType<typeof useDeeper>

/** The lines of the three as they stand under each other. All that is there within `grace` ms stands in one
 * order, whichever came first; what comes later stands under that. So none ever moves another. */
export function useStanding({ of, told, isThere }: Deeper, grace: number) {
  const standing = shallowRef<{ from: From; hits: DeepHit[] }[]>([])
  /** The three have had their time: what is not there now is slow. */
  const isLate = ref(false)
  let timer: number | undefined
  function take(): void {
    const there = FROM.filter((from) => isThere(from) && (told[from].value.artifacts.length || !told[from].value.left))
    if (!isLate.value && there.length < FROM.length) return
    const last = standing.value.at(-1)?.from // which grows: nothing is under it yet
    const hits = (from: From) => told[from].value.artifacts
    standing.value = [
      ...standing.value.map((one) => (one.from === last ? { from: last, hits: hits(last) } : one)),
      ...there.filter((from) => hits(from).length && !standing.value.some((one) => one.from === from)).map((from) => ({ from, hits: hits(from) })),
    ]
  }
  watch(of, (now) => {
    clearTimeout(timer)
    standing.value = []
    isLate.value = false
    if (!now) return
    timer = window.setTimeout(() => { isLate.value = true; take() }, grace)
    take() // what a page held when it was left is there already
  }, { flush: 'sync', immediate: true })
  watch(FROM.map((from) => told[from]), take, { flush: 'sync' })
  onBeforeUnmount(() => clearTimeout(timer))
  return { standing, isLate }
}

/** One or two that are called nearly as `asked` is, for when nothing is found; '' asks for none. That it
 * can't be said is no failure of anything. */
export function useClosest(level: () => string | null, asked: () => string) {
  const close = shallowRef<{ of: string; hits: Hit[] }>({ of: '', hits: [] })
  usePoll({
    ask: async (signal) => {
      const of = asked()
      return { of, hits: of ? (await get<{ artifacts: Hit[] }>(inLevel(level() ?? '', 'search', 'closest'), { text: of }, signal)).artifacts : [] }
    },
    got: (answer) => { close.value = answer },
    every: () => null,
    key: asked,
    own: 'all',
  })
  return computed(() => (close.value.of && close.value.of === asked() ? close.value.hits : []))
}

// -- in words --------------------------------------------------------------------------------------

/** Where it opens. A table without an artifact has its name alone. */
export const placeOfHit = (level: string, { id, ...hit }: DeepHit): string =>
  (id === null ? openNamed(level, 'lake_table', hit.name) : openIn(level, { ...hit, id }))
export const toldOf = (level: string, { id, ...hit }: DeepHit): string | undefined => (id !== null && isToldBy(level, { ...hit, id }) ? id : undefined)

/** Whether the line that was found says no more than the name of its artifact, as its level has it. */
export function isOnlyName(name: string, line: readonly Piece[]): boolean {
  const all = line.map(({ text }) => text).join('')
  return !all || all === name || `personal:${all}` === name
}
/** The line it was found in, with `words` marked; none for one that says no more than its name does. */
export function lineOf(hit: DeepHit, words: readonly string[]): Piece[] {
  const plain = (text: string): Piece => ({ text, hit: false })
  if (hit.columns) { // `orders.customer` is a table's and a column's
    const parts = words.flatMap((word) => word.split('.')).filter((part) => /[\p{L}\p{N}]/u.test(part))
    return [
      ...hit.columns.flatMap(({ name, type }, at) => [...(at ? [plain(' · ')] : []), ...marked(name, parts), plain(` ${type}`)]),
      ...(hit.more_columns ? [plain(` and ${hit.more_columns} more`)] : []),
    ]
  }
  const pieces = piecesOf(hit.snippet)
  return hit.line ? [plain(`Line ${hit.line}: `), ...pieces] : pieces
}
/** How far a task is: `3 days late`, `waiting`, `done`; '' for one that is open and has no day. */
export function howFar({ task }: DeepHit): string {
  if (!task) return ''
  const { status, due } = task
  return isClosed(task) ? lower(status) : [status === 'open' ? '' : lower(status), due ? dueText({ status, due }, midnight()) : ''].filter(Boolean).join(' · ')
}
/** Those of the three that are still looked into, in words. */
export function inWords(some: readonly From[]): string {
  const names = some.map((from) => SOURCES[from].what)
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names.join()
}
/** What is to be said of what one of them knows: how old it is, and what it is without. */
export const besides = ({ left, lost, at }: Told): string => [
  at ? `as of ${startedAt(at)}` : '',
  left ? `${many(left, 'table')} still to look into` : '',
  lost ? `${many(lost, 'table')} can’t be read` : '',
].filter(Boolean).join(' · ')
