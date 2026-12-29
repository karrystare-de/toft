// What Ctrl+K and screen 4 look into beside what a thing is called and what a document says: the SQL of
// the saved queries, the tasks, and the columns of the lakes' tables (`search/sql`, `search/tasks` and
// `search/columns` in `screens/search.py`). Each is a question of its own, asked once the names are there:
// so these come as fast as if nothing else was looked for, and one that is slow or broken holds nobody up.
import { computed, onBeforeUnmount, ref, type ShallowRef, shallowRef, watch } from 'vue'
import { type Failure, failureOf, get, inLevel, type Issue, type Query, warningsOf } from '../../api'
import type { Place } from '../../looking'
import { bare, marked, type Piece, piecesOf } from '../../marks'
import { untilNextLook, usePoll } from '../../poll'
import { atWords } from '../../sought'
import { many } from '../../text'
import { midnight, timed } from '../../time'
import { isToldBy, openIn, openNamed } from '../artifacts/address'
import type { Hit } from '../artifacts/shapes'
import { dueText, isClosed, lower, type Status } from '../tasks/tasks'

export const FROM = ['sql', 'tasks', 'columns'] as const
export type From = (typeof FROM)[number]
/** `name`: of its lines. `what`: is looked into. */
const SOURCES: Record<From, { name: string; what: string }> = {
  sql: { name: 'In the SQL of queries', what: 'the SQL of the queries' },
  tasks: { name: 'Tasks', what: 'the tasks' },
  columns: { name: 'Tables in the lakes', what: 'the tables’ columns' },
}
/** `id` is null for a table that toft did not write, and `updated_at` for every table. */
export interface DeepHit extends Omit<Hit, 'id' | 'updated_at'> {
  id: string | null
  updated_at: string | null
  /** The number of the line of its SQL that `snippet` is. */
  line?: number
  task?: { status: Status; due: string | null; late: boolean }
  /** The first of its columns that match, and how many more do; of one that was found by its name, the first it has. */
  columns?: { name: string; type: string }[]
  more_columns?: number
  /** The words that a table was found by, in its name and in its columns' names: what was typed says more, as an alias. */
  marks?: { name: string[]; columns: string[] }
}
/** Of the tables, `left` are still to be looked into (null: how many is not known yet), `lost` can't be, and
 * what is known is as of `at`. */
export interface Deep { artifacts: DeepHit[]; more: boolean; left?: number | null; lost?: number; at?: string | null }
/** Whether the server has said all of it: only it knows, as another page may be the one that looks. */
const isAll = ({ left }: Deep): boolean => left === 0 || left === undefined

/** What one of them said, `of` which question; '' for none. `warnings`: what it is without. */
export interface Told extends Deep { of: string; failure: Failure | null; warnings: Issue[] }
export const NOTHING: Told = { artifacts: [], more: false, of: '', failure: null, warnings: [] }
/** `text`, and the filters. */
export type Question = Query & { text: string; limit: number }

export const keyOf = ({ id, type, name }: Pick<DeepHit, 'id' | 'type' | 'name'>): string => id ?? `${type} ${name}`
/** What is known now, with the lines that were there where they are: more tables only come under them, up
 * to `most`, and a better one pushes none away. */
function grown(before: readonly DeepHit[], now: readonly DeepHit[], most: number): DeepHit[] {
  const has = new Set(before.map(keyOf))
  return [...before, ...now.filter((hit) => !has.has(keyOf(hit)))].slice(0, most)
}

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
          last = { ...last, ...more, artifacts: grown(last.artifacts, artifacts, Number(question.limit)), warnings: warningsOf(signal) }
          if (isAll(last) || signal.aborted) return last
          told.value = last
          await untilNextLook(signal)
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
  const isWhole = (from: From) => isThere(from) && isAll(told[from].value)
  /** What can't be looked into, or not whole, and why: the words that were typed are never in it. */
  const failures = computed<Issue[]>(() => FROM.flatMap((from) => {
    const { failure, warnings } = told[from].value
    if (!isThere(from)) return []
    return [...warnings, ...(failure ? [{ code: failure.code, message: `${SOURCES[from].what} can’t be looked into: ${failure.message}`, hint: failure.hint }] : [])]
  }))
  return { of, told, isThere, isWhole, failures }
}
export type Deeper = ReturnType<typeof useDeeper>

/** Some lines of one of them; `isMore`: it has others further up. */
export interface Standing { from: From; hits: DeepHit[]; isMore: boolean }
/** The lines of the three as they stand under each other. All that is there within `grace` ms stands in one
 * order, whichever came first; what comes later stands under that, also the rest of one that stands further
 * up. So none ever moves another, and none is left out. */
export function useStanding({ of, told, isThere, isWhole }: Deeper, grace: number) {
  const standing = shallowRef<Standing[]>([])
  /** The three have had their time: what is not there now is slow. */
  const isLate = ref(false)
  let timer: number | undefined
  function take(): void {
    const there = FROM.filter((from) => isWhole(from) || (isThere(from) && told[from].value.artifacts.length))
    if (!isLate.value && there.length < FROM.length) return
    let now = standing.value
    for (const from of there) {
      const [has, isMore] = [new Set(now.flatMap((one) => (one.from === from ? one.hits.map(keyOf) : []))), now.some((one) => one.from === from)]
      const hits = told[from].value.artifacts.filter((hit) => !has.has(keyOf(hit)))
      const last = now.at(-1)
      if (!hits.length) continue
      // the last one grows: nothing is under it yet
      now = last?.from === from ? [...now.slice(0, -1), { ...last, hits: [...last.hits, ...hits] }] : [...now, { from, hits, isMore }]
    }
    standing.value = now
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
/** What stands over some lines of one of them. */
export function headOf({ from, isMore }: Standing): string {
  const { name } = SOURCES[from]
  return isMore ? `More ${name.charAt(0).toLowerCase()}${name.slice(1)}` : name
}

/** One or two that are called nearly as `asked` is, for when nothing is found; '' asks for none. That it
 * can't be said is no failure of anything: there is none then. `isAsking`: the answer is still to come. */
export function useClosest(level: () => string | null, asked: () => string) {
  const close = shallowRef<{ of: string; hits: Hit[] }>({ of: '', hits: [] })
  usePoll({
    ask: async (signal) => {
      const of = asked()
      if (!of) return { of, hits: [] }
      return get<{ artifacts: Hit[] }>(inLevel(level() ?? '', 'search', 'closest'), { text: of }, signal)
        .then(({ artifacts }) => ({ of, hits: artifacts }), () => ({ of, hits: [] }))
    },
    got: (answer) => { close.value = answer },
    every: () => null,
    key: asked,
    own: 'all',
  })
  return {
    close: computed(() => (close.value.of && close.value.of === asked() ? close.value.hits : [])),
    isAsking: computed(() => !!asked() && close.value.of !== asked()),
  }
}

// -- in words --------------------------------------------------------------------------------------

/** Where it opens: a document that was found by its text at the line that shows, with the words `typed` lit. A
 * table without an artifact has its name alone. */
export function placeOfHit(level: string, { id, ...hit }: DeepHit, typed = ''): Place {
  if (id === null) return openNamed(level, 'lake_table', hit.name)
  const address = openIn(level, { ...hit, id })
  return hit.in_text && typed ? atWords(address, { id, text: typed, snippet: hit.snippet }) : address
}
export const toldOf = (level: string, { id, ...hit }: DeepHit): string | undefined => (id !== null && isToldBy(level, { ...hit, id }) ? id : undefined)

/** Whether the line that was found says no more than the name of its artifact, as its level has it. */
export function isOnlyName(name: string, line: readonly Piece[]): boolean {
  const all = line.map(({ text }) => text).join('')
  return !all || all === name || `personal:${all}` === name
}
/** Its name, with those of `words` (`wordsOf`) marked that it was found by. */
export const nameOf = ({ name, marks }: DeepHit, words: readonly string[]): Piece[] => marked(name, marks?.name ?? words.map(bare))
/** The line it was found in, marked; none for one that says no more than its name does. */
export function lineOf(hit: DeepHit): Piece[] {
  const plain = (text: string): Piece => ({ text, hit: false })
  if (hit.columns) {
    return [
      ...hit.columns.flatMap(({ name, type }, at) => [...(at ? [plain(' · ')] : []), ...marked(name, hit.marks?.columns ?? []), plain(` ${type}`)]),
      ...(hit.more_columns ? [plain(` and ${hit.more_columns} more`)] : []),
    ]
  }
  const pieces = piecesOf(hit.snippet)
  return hit.line ? [plain(`Line ${hit.line}: `), ...pieces] : pieces
}
/** How far a task is: `3 days late`, `waiting · to chase since yesterday`, `done`; '' for one that is open and has no
 * day. Of a table, that toft did not write it: it has no artifact then, so no tags, no links and no day. */
export function howFar({ id, task }: DeepHit): string {
  if (!task) return id === null ? 'no artifact' : ''
  const { status, due } = task
  return isClosed(task) ? lower(status) : [status === 'open' ? '' : lower(status), due ? dueText({ status, due }, midnight()) : ''].filter(Boolean).join(' · ')
}
/** Those of the three that are still looked into, in words. */
export function inWords(some: readonly From[]): string {
  const names = some.map((from) => SOURCES[from].what)
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names.join()
}
const NEW = 3000 // ms: what is known of the tables since less than that is as good as new
/** As of when the tables are known, where no head of theirs says it (`besidesOf`): one that was written since is
 * not found, and is no table that isn't there. */
export function tablesAsOf({ at }: Told): string {
  return at && Date.now() - Date.parse(at) > NEW ? `The tables are known as of ${timed(at)}: one that was written since is not found yet. Look again in a moment.` : ''
}
/** What is to be said beside its head of what is known of the `columns`: how old it is, and what it is without. */
export function besidesOf({ from, isMore }: Standing, { left, lost, at }: Told): string {
  if (from !== 'columns' || isMore) return ''
  return [
    at ? `as of ${timed(at)}` : '',
    left ? `${many(left, 'table')} still to look into` : '',
    lost ? `${many(lost, 'table')} can’t be read` : '',
  ].filter(Boolean).join(' · ')
}
