// The names of a profile's tables and columns, for a box on that profile to offer (ticket 126). The tenant
// keeps them; the console reads them there with no word to the database (`toft.console.screens.names`). Two
// things ask that: a load, which its reader starts, and the columns of one table, at its first dot in the
// box or with Ctrl+Space there. Production is asked about before either.
//
// Its reader may pick another profile while an answer is on its way. What it does then is for the profile
// that was asked about: each function here has that one as `its`, and looks at `of` only as it begins.
import { computed, nextTick, ref, shallowReactive, shallowRef, watch } from 'vue'
import { ACTS } from '../../acts'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import type { ProfileTable } from '../../editor/names'
import { atOnce, saw, turn, useClaim } from '../../following'
import { shownKeys } from '../../keys'
import { notActive } from '../../levels'
import { attempt, awayFrom, tell, tellFailure, whyIn } from '../../notices'
import { usePoll } from '../../poll'
import { number, visible } from '../../text'
import type { Started } from '../search/form'
import { failureIn, follow } from '../search/started'
import type { ProfileNames, Yes } from './shapes'
import type { useYeses } from './yeses'

/** What the names are of: a profile, and whether it is one of production. */
export interface Of { name: string; production: boolean }
interface Begun { asks: string[]; started: string | null; yes: Yes | null }
/** What stands before a read of production: of all names, or of the columns of one `table`. */
export interface Question { on: string; said: string; holds: number; table: string | null; again: () => void }

/** A load that runs, as far as this page knows it. `cancelled`: its cancel was pressed; it may go on a while. */
interface Load { id: string; now: Started | null; cancelled: boolean }

const LATER = 30_000 // ms: another page or a terminal may load them
const READING = 'reading'
const NONE: ProfileNames = { state: 'none', count: 0, loaded_at: null, more: false, left_out: 0, mark: null, whole: true, tables: [], loading: null }
/** `sales.orders`, or its name alone where it is named so. */
const called = ({ own, schema, name }: ProfileTable): string => visible(own || schema === null ? name : `${schema}.${name}`)
export const tablesOf = (count: number): string => (count === 1 ? '1 table' : `${number(count)} tables and views`)

export type NamesHere = ReturnType<typeof useProfileNames>
/** Those of the profile that `of` gives, if any. `runs`: a yes of this page is for its runs too, as the Scratch
 * page's is. `offer`: opens the list at the cursor, once a question about it is answered. */
export function useProfileNames(level: string, of: () => Of | undefined, yeses: Pick<ReturnType<typeof useYeses>, 'idOf' | 'until' | 'takes' | 'end'>, runs: boolean, offer: () => void) {
  const all = shallowReactive(new Map<string, ProfileNames>())
  const isPersonal = level === 'personal'
  const kept = computed(() => all.get(of()?.name ?? '') ?? null)
  const tables = computed(() => (kept.value?.state === 'kept' ? kept.value.tables : NONE.tables))
  const at = (name: string, ...more: string[]) => inLevel(level, 'names', name, ...more)

  interface Look { name: string; no: number; answer: ProfileNames }
  let looks = 0
  const newest = new Map<string, number>() // of each profile, the look that shows
  const lookAt = async (name: string, signal?: AbortSignal): Promise<Look> => {
    const no = (looks += 1)
    return { name, no, answer: await get<ProfileNames>(at(name), { mark: all.get(name)?.mark ?? undefined }, signal) }
  }
  function take({ name, no, answer }: Look): void {
    if (no < (newest.get(name) ?? 0)) return // it was asked before what shows now
    newest.set(name, no)
    const was = all.get(name)?.tables ?? []
    const anew = new Map(answer.tables.map((table) => [table.number, table]))
    // the same list as before unless something in it is new: the box makes its offers of each list once
    const now = answer.whole ? answer.tables : anew.size ? was.map((table) => anew.get(table.number) ?? table) : was
    all.set(name, { ...answer, tables: now })
    // one that this page follows ends when that says so: the look may have begun before it did
    const [id, had] = [answer.loading, loads.get(name)?.id]
    if (id && !ended.has(id) && (!had || ended.has(had))) loads.set(name, { id, now: null, cancelled: false })
  }
  const { failure: unread, now: look } = usePoll<Look | null>({
    async ask(signal) {
      const name = of()?.name
      return !name || isPersonal ? null : lookAt(name, signal)
    },
    got(said) { if (said) take(said) },
    every: () => (of() && !isPersonal ? LATER : null),
    whenShown: true,
    key: () => of()?.name,
    own: 'failure',
  })
  /** Look at what is kept of the profile now, whichever one shows; why not, when the console gives no answer. */
  async function learn(name: string): Promise<Failure | null> {
    try {
      take(await lookAt(name))
      return null
    } catch (error) {
      void look() // which says so, and asks again
      return failureOf(error)
    }
  }

  // -- a load -------------------------------------------------------------------------------------

  const failed = shallowReactive(new Map<string, Issue>()) // why the last load of a profile did not end well
  const begins = shallowReactive(new Set<string>()) // the profiles whose load is being started
  const loads = shallowReactive(new Map<string, Load>())
  const ended = new Set<string>() // the loads that this page knows the end of
  const here = computed(() => loads.get(of()?.name ?? '') ?? null)
  const loading = computed(() => here.value?.id ?? null)
  const starting = computed(() => begins.has(of()?.name ?? ''))
  const cancelling = computed(() => !!here.value?.cancelled)
  const runId = computed(() => here.value?.now?.run_id ?? null)
  useClaim(() => loading.value)
  const read = ref('') // what the last load here came to, for who hears the page: a notice or an error is read out itself
  /** The load `id` of the profile runs no more; null for `now` when the console started anew: what came of
   * it is in the names. Its line says that it runs until that is known. */
  async function ends(name: string, id: string, now: Started | null): Promise<void> {
    ended.add(id)
    if (now) saw(id)
    await learn(name)
    if (loads.get(name)?.id === id) loads.delete(name)
    if (!now) return
    const { state, count = 0 } = all.get(name) ?? NONE
    const why = failureIn(now)
    const late = now.warnings.find(({ code }) => code === 'NAMES_NOT_KEPT')
    if (why?.code === 'JOB_CANCELLED') tell(state === 'kept' ? `Cancelled: the names of ${visible(name)} from before are still offered` : `Cancelled: no name of ${visible(name)} is kept`, { on: awayFrom(level, 'the names of a profile were not loaded: that was cancelled.') })
    else if (why) failed.set(name, why)
    else if (late) tell(`${late.message.charAt(0).toUpperCase()}${late.message.slice(1)}`, { hint: late.hint, on: awayFrom(level, 'the names of a profile were not kept.', whyIn(level)) })
    else if (of()?.name === name) read.value = `Read the names of ${tablesOf(count)} of ${visible(name)}`
  }
  usePoll<{ id: string; name: string; now: Started | null } | null>({
    async ask(signal) {
      const [id, name] = [loading.value, of()?.name]
      if (!id || !name) return null
      try {
        return { id, name, now: await get<Started>(inLevel(level, 'started', id), {}, signal) }
      } catch (error) {
        if (failureOf(error).code !== 'STARTED_NOT_FOUND') throw error
        return { id, name, now: null }
      }
    },
    got(said) {
      if (!said || ended.has(said.id)) return
      const { id, name, now } = said
      if (now) loads.set(name, { id, now, cancelled: !!loads.get(name)?.cancelled })
      if (!now || now.ended) void ends(name, id, now)
    },
    every: () => (loading.value && !ended.has(loading.value) ? 1000 : null),
    turn: () => (loading.value ? here.value?.now ? turn() : atOnce() : undefined),
    key: () => loading.value,
    own: 'all', // it is asked again, and the button goes on to say that it loads; what it says besides is told as it ends
  })
  /** How many names it has read; null while nobody knows. */
  const soFar = computed(() => {
    const { tables: many } = here.value?.now?.report ?? {}
    return typeof many === 'number' ? many : null
  })

  const question = shallowRef<Question | null>(null)
  // a yes would be to the profile that was asked about, and the page shows another
  watch(() => of()?.name, () => {
    question.value = null
    read.value = ''
  })
  const sending = (its: Of, said: boolean) => ({ once: crypto.randomUUID(), runs, ...(its.production && { yes: yeses.idOf(its.name), said }) })
  /** What the console said of production: true when it asks first. */
  function asksFirst(its: Of, begun: Begun, table: string | null, again: () => void): boolean {
    if (begun.yes || its.production) yeses.takes(its.name, begun.yes)
    if (!begun.asks.length) return false
    if (of()?.name === its.name) question.value = { on: its.name, said: begun.asks.join(' '), holds: begun.yes?.holds_s ?? 0, table, again }
    return true
  }
  /** `said`: its reader said yes to the question about it. */
  async function load(said = false, its = of()): Promise<void> {
    if (!its) return
    begins.add(its.name)
    failed.delete(its.name)
    question.value = null
    read.value = ''
    try {
      const begun = await post<Begun>(at(its.name, 'load'), sending(its, said))
      if (!asksFirst(its, begun, null, () => void load(true, its)) && begun.started) loads.set(its.name, { id: begun.started, now: null, cancelled: false })
    } catch (error) {
      failed.set(its.name, failureOf(error))
      if (said) void yeses.end(its.name).catch(() => undefined)
    } finally {
      begins.delete(its.name)
    }
  }
  async function cancel(): Promise<void> {
    const [name = '', its, run] = [of()?.name, here.value, runId.value]
    if (!its || !run || its.cancelled) return
    const says = (cancelled: boolean) => {
      const now = loads.get(name)
      if (now?.id === its.id) loads.set(name, { ...now, cancelled })
    }
    says(true)
    await attempt(() => post(inLevel(level, 'runs', run, 'cancel')), (failure) => {
      if (failure.code === 'NOT_A_RUNNING_JOB') return // somebody cancelled it before, or it is just ending
      says(false)
      tellFailure(failure)
    })
  }
  async function forget(): Promise<void> {
    const name = of()?.name
    if (!name) return
    await attempt(async () => {
      const { forgotten } = await post<{ forgotten: number }>(at(name, 'forget'))
      newest.set(name, (looks += 1)) // what a look says that began before this is over
      all.set(name, NONE)
      read.value = ''
      tell(`Forgot the names of ${tablesOf(forgotten)} of ${visible(name)}`, { on: awayFrom(level, 'the names of a profile were forgotten.') })
    })
    void look()
  }

  // -- the columns of a table ---------------------------------------------------------------------

  /** Those that are being read, and why others could not be: a dot does not try these again. */
  const columns = shallowReactive(new Map<string, typeof READING | Issue>())
  const keyOf = (name: string, table: ProfileTable) => `${name} ${table.number}`
  async function wants(table: ProfileTable, asked: boolean, said = false, its = of()): Promise<void> {
    if (!its || notActive(level)) return
    const { name } = its
    const key = keyOf(name, table)
    if (columns.get(key) === READING) return
    if (!asked && (columns.has(key) || (its.production && !yeses.until(name)))) return
    question.value = null
    columns.set(key, READING)
    let why: Issue | null
    try {
      const begun = await post<Begun>(at(name, 'columns'), { table: table.number, ...sending(its, said) })
      if (asksFirst(its, begun, called(table), () => { void wants(table, true, true, its); void nextTick(offer) })) return void columns.delete(key)
      why = begun.started ? failureIn(await follow(level, begun.started, ({ ended: over }) => over)) : null
    } catch (error) {
      why = failureOf(error)
      if (said) void yeses.end(name).catch(() => undefined)
    }
    // another page may have loaded them again, or forgotten them: then there is nothing to say of this table
    const lost = !why || why.code === 'NAMES_CHANGED' ? await learn(name) : null
    const isUnread = all.get(name)?.tables.some((one) => one.number === table.number && !one.columns)
    if (isUnread) columns.set(key, why ?? lost ?? new Failure({ code: 'NOT_SAID', message: 'the console did not say them' }))
    else columns.delete(key)
  }
  /** What the list of names says at the dot of a table whose columns are not there. */
  const says = computed(() => {
    const [its, how, fixed] = [of(), new Map(columns), notActive(level)]
    const isAsked = !!its?.production && !yeses.until(its.name)
    return (table: ProfileTable): string => {
      const now = how.get(keyOf(its?.name ?? '', table))
      const name = called(table)
      if (now && now !== READING && now.code === 'NO_COLUMNS') return `The database gave no column of ${name}: it may be gone since. Load the names again`
      if (now && now !== READING) return `The columns of ${name} can’t be read: ${visible(now.message)}. Ctrl+Space tries again`
      if (fixed) return `Nobody has read the columns of ${name}. ${fixed}`
      if (isAsked && !now) return `${visible(its?.name ?? '')} is production: Ctrl+Space asks before it reads the columns of ${name}`
      return `Reading the columns of ${name}…`
    }
  })
  /** What there is to say at a dot when there are no names to offer. */
  const none = computed(() => {
    const [its, state] = [of(), kept.value?.state]
    if (!its || !state || state === 'kept') return undefined
    const [name, key] = [visible(its.name), shownKeys(ACTS.loadNames).join('+')]
    if (loading.value || starting.value) return `The names of ${name} are being read`
    const [why, how] = state === 'none' ? [`The names of ${name} are not loaded`, `${key} loads them`] : [`${name} points somewhere else since its names were read`, `${key} loads them again`]
    return `${why}. ${notActive(level) ?? how}`
  })
  /** What the box offers, in a line. */
  const offers = computed(() => {
    const [its, { count = 0, more = false } = NONE] = [of(), kept.value ?? NONE]
    return its && count && tables.value.length ? `Names of ${more ? 'the first ' : ''}${tablesOf(count)} of ${visible(its.name)}` : undefined
  })
  const failure = computed(() => failed.get(of()?.name ?? '') ?? null)
  return { kept, tables, says, none, offers, unread, failure, starting, loading, cancelling, runId, soFar, read, question, isPersonal, load, cancel, forget, wants }
}
