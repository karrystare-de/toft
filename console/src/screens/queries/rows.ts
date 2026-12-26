// The rows of a run, from a cursor that the console's server holds: this page has its id. It asks
// for the next batch when its reader does, and says that it goes when they leave; the server
// closes the cursor for either, and by itself some minutes after the last batch was asked for
// (`idle_s`), or once this page asks nothing more.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { failureOf, get, inLevel, type Issue, post, sayLast } from '../../api'
import type { BegunRows, Cell, Column, Told } from './shapes'

/** The rows one page keeps: the first go as more come. */
export const KEPT = 5000
const QUICK = 100 // ms between two looks at a batch on its way, at first
const SLOW = 1000
const OPEN = 15_000 // between two looks at a cursor that waits for its reader: it may have closed
const UNREACHED = 5000 // after no answer
/** How many runs this console's pages got to know: a list of last runs beside one is asked anew. */
export const runsKnown = ref(0)

/** The call that writes every row to a file, but for where to: what was read, as it was read, with
 * the values it was given. It is in this page's memory only, and goes with the rows. */
export interface Everything {
  operation: 'db.download' | 'dataset.download'
  sent: Record<string, string>
  /** What the file is named after. */
  file: string
  /** To show in its form: the statement, what it runs on, and each value by its bind. */
  sql?: string
  on?: string
  values?: [bind: string, value: string][]
}
/** What was run, to say it over its rows: a query, or a look at a lake's table. */
export interface Ran {
  from: string
  all: Everything
  what: 'query' | 'table'
  size: number
  /** How its refusal is told, when a box holds what was sent: asked once, as it ends with it. */
  placed?: (issue: Issue) => Issue
}
/** Asks for the whole texts of cells that are cut, by their places among the rows that show. */
export type Whole = (cells: readonly (readonly [row: number, column: number])[]) => Promise<string[]>
export interface Shown {
  ran: Ran
  cursor: string
  state: string
  how: string | null
  idle: number
  error: Issue | null
  runId: string | null
  columns: Column[]
  rows: Cell[][]
  /** The batch each row came in, and its place there: what a cut cell is asked for by. */
  places: [batch: number, row: number][]
  /** Rows that came before the first one here, and went. */
  before: number
  batches: number
  /** When its first rows came. */
  at: Date | null
  /** Why the console said nothing the last time: it is asked again. */
  unreached: Issue | null
  /** Whether this page closed it because what it reads was not here any more. */
  gone: boolean
}

/** `left` is told when its reader leaves the page and a cursor was open. */
export function useRows(level: () => string, left: () => void) {
  const shown = shallowRef<Shown | null>(null)
  let timer: number | undefined
  let gone = false
  let turn = 0 // of the runs this page started: an answer for an earlier one is nobody's
  const there = level() // where its cursor is

  const live = computed(() => !!shown.value && shown.value.state !== 'ended')
  const at = (...more: string[]) => inLevel(there, 'cursors', shown.value?.cursor ?? '', ...more)

  /** Start a run: what keeps it from starting, or nothing. The rows of the one before go. `ran` is
   * what to say over its rows, by the answer when that knows better what was run. */
  async function start(path: string[], body: object, ran: Ran | ((begun: BegunRows) => Ran)): Promise<Omit<BegunRows, 'started'>> {
    const mine = ++turn
    const begun = await post<BegunRows>(inLevel(there, ...path), body)
    if (!begun.started) return begun
    if (gone || mine !== turn) {
      sayLast(inLevel(there, 'cursors', begun.started, 'end'), { why: 'left' })
      return { ...begun, problems: [], asks: [] }
    }
    leave()
    shown.value = {
      ran: typeof ran === 'function' ? ran(begun) : ran, cursor: begun.started, state: 'opening', how: null, idle: 0, error: null, runId: null, columns: [], rows: [], places: [],
      before: 0, batches: 0, at: null, unreached: null, gone: false,
    }
    look(0)
    return begun
  }

  function look(after: number): void {
    clearTimeout(timer)
    if (gone || !live.value) return
    timer = window.setTimeout(() => void ask(after), after)
  }
  async function ask(waited: number): Promise<void> {
    const was = shown.value
    if (!was || gone) return
    const same = () => !gone && shown.value?.cursor === was.cursor && live.value
    try {
      const told = await get<Told>(at(), { have: was.batches })
      if (!same()) return
      took(told)
    } catch (error) {
      if (!same()) return
      const { code, message, hint } = failureOf(error)
      const now = shown.value ?? was
      // its rows here are all there will be; any other failure may pass
      if (code === 'ROWS_NOT_FOUND') shown.value = { ...now, state: 'ended', how: 'failed', error: { code, message, hint } }
      else {
        shown.value = { ...now, unreached: { code, message, hint } }
        look(UNREACHED)
        return
      }
    }
    look(shown.value?.state === 'open' ? OPEN : Math.min(SLOW, Math.max(QUICK, 1.5 * waited)))
  }
  function took(told: Told): void {
    const now = shown.value
    if (!now) return
    const { batch } = told
    const fresh = batch && batch.number > now.batches ? batch : null
    const rows = fresh ? [...now.rows, ...fresh.rows] : now.rows
    const places = fresh ? [...now.places, ...fresh.rows.map((_, row): [number, number] => [fresh.number, row])] : now.places
    const over = Math.max(0, rows.length - KEPT)
    if (told.run_id && !now.runId) runsKnown.value += 1
    shown.value = {
      ...now,
      // the server has a batch that did not come with this answer: it is on its way still
      state: !fresh && told.batches > now.batches ? 'reading' : told.state,
      how: told.how, idle: told.idle_s, error: told.error && (now.ran.placed?.(told.error) ?? told.error), runId: told.run_id ?? now.runId,
      columns: fresh && !now.columns.length ? fresh.columns : now.columns,
      rows: over ? rows.slice(over) : rows, places: over ? places.slice(over) : places, before: now.before + over,
      batches: fresh ? fresh.number : now.batches, at: now.at ?? (fresh ? new Date() : null), unreached: null,
    }
  }

  async function next(): Promise<void> {
    const now = shown.value
    if (now?.state !== 'open') return
    shown.value = { ...now, state: 'reading' }
    await say('next', { after: now.batches })
  }
  /** Close it, or stop the batch or the close that is on its way. `isGone`: nobody asked, but what
   * it reads is not here any more. */
  async function end(isGone = false): Promise<void> {
    const now = shown.value
    if (!now || !live.value) return
    if (isGone) shown.value = { ...now, gone: true }
    await say('end', { why: now.state === 'open' ? 'closed' : 'cancelled' })
  }
  async function say(what: string, body: object): Promise<void> {
    const cursor = shown.value?.cursor
    try {
      await post(at(what), body)
    } catch (error) {
      const { code, message, hint } = failureOf(error)
      if (shown.value?.cursor === cursor && code !== 'ROWS_NOT_FOUND') shown.value = { ...shown.value as Shown, unreached: { code, message, hint } }
    }
    if (shown.value?.cursor === cursor) look(0)
  }

  /** The whole texts of cells that are cut, in their order: all of them, or it fails. */
  const whole: Whole = async (cells) => {
    const asked = cells.map(([row, column]) => [...shown.value?.places[row] ?? [0, 0], column])
    return (await post<{ texts: string[] }>(at('cells'), { cells: asked })).texts
  }

  /** Let the server close it and forget its rows. Whether a cursor was open. */
  function leave(): boolean {
    clearTimeout(timer)
    const now = shown.value
    if (!now) return false
    const was = live.value
    if (now.how !== 'left') sayLast(at('end'), { why: 'left' })
    shown.value = null
    return was
  }
  // A closed tab, a reload, another address. The page may be shown again as it was (the browser's
  // back): its rows are still here, and its cursor is not.
  function hidden(): void {
    const now = shown.value
    leave()
    if (now) shown.value = now.state === 'ended' ? now : { ...now, state: 'ended', how: 'left' }
  }
  // Edge ends a page now and then without a `pagehide`, so it is said at `beforeunload` already,
  // unless the browser asks: its reader may stay then. What makes it ask has a listener too, so
  // the one here is put behind them all.
  const last = (event: Event) => { if (!event.defaultPrevented) hidden() }
  const goes = () => window.addEventListener('beforeunload', last, { once: true })
  const unwatch = watch(live, (on) => {
    if (on) window.addEventListener('beforeunload', goes, { capture: true })
    else window.removeEventListener('beforeunload', goes, { capture: true })
  }, { flush: 'sync' })
  onMounted(() => window.addEventListener('pagehide', hidden))
  onBeforeUnmount(() => {
    gone = true
    window.removeEventListener('pagehide', hidden)
    if (leave()) left()
    unwatch()
  })
  return { shown, live, start, next, end, whole }
}
