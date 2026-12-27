// The names of a profile's tables and columns, for a box on that profile to offer (ticket 126). The tenant
// keeps them; the console reads them there with no word to the database (`toft.console.screens.names`). Two
// things ask that: a load, which its reader starts, and the columns of one table, at its first dot in the
// box or with Ctrl+Space there. Production is asked about before either.
import { computed, nextTick, ref, shallowReactive, shallowRef } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post } from '../../api'
import type { ProfileTable } from '../../editor/names'
import { atOnce, saw, turn, useClaim } from '../../following'
import { notActive } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { number } from '../lakes/words'
import type { Started } from '../search/form'
import { failureIn, follow } from '../search/started'
import type { ProfileNames, Yes } from './shapes'
import type { useYeses } from './yeses'

/** What the names are of: a profile, and whether it is one of production. */
export interface Of { name: string; production: boolean }
interface Begun { asks: string[]; started: string | null; yes: Yes | null }
/** What stands before a read of production: of all names, or of the columns of one `table`. */
export interface Question { on: string; said: string; holds: number; table: string | null; again: () => void }

const LATER = 30_000 // ms: another page or a terminal may load them
const READING = 'reading'
const NONE: ProfileNames = { state: 'none', count: 0, loaded_at: null, more: false, mark: null, whole: true, tables: [], loading: null }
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

  function take(name: string, answer: ProfileNames): void {
    const was = all.get(name)?.tables ?? []
    const anew = new Map(answer.tables.map((table) => [table.number, table]))
    // the same list as before unless something in it is new: the box makes its offers of each list once
    const now = answer.whole ? answer.tables : anew.size ? was.map((table) => anew.get(table.number) ?? table) : was
    all.set(name, { ...answer, tables: now })
  }
  const { failure: unread, now: look } = usePoll<{ name: string; answer: ProfileNames } | null>({
    async ask(signal) {
      const name = of()?.name
      if (!name || isPersonal) return null
      return { name, answer: await get<ProfileNames>(at(name), { mark: all.get(name)?.mark ?? undefined }, signal) }
    },
    got(said) { if (said) take(said.name, said.answer) },
    every: () => (of() && !isPersonal ? LATER : null),
    whenShown: true,
    key: () => of()?.name,
    own: 'failure',
  })

  // -- a load -------------------------------------------------------------------------------------

  const failed = shallowReactive(new Map<string, Issue>()) // why the last load of a profile did not end well
  const starting = ref(false)
  const loading = computed(() => kept.value?.loading ?? null)
  const job = shallowRef<{ id: string; now: Started } | null>(null)
  const going = computed(() => (job.value?.id === loading.value ? job.value?.now ?? null : null))
  useClaim(() => loading.value)
  let over = '' // the last one that ended
  /** The load `id` of the profile runs no more: the line says so once it knows what came of it. */
  async function rests(name: string, id: string): Promise<void> {
    await look()
    const now = all.get(name)
    if (now?.loading === id) all.set(name, { ...now, loading: null }) // the look failed
  }
  const isOffered = (name: string) => all.get(name)?.state === 'kept'
  usePoll<{ id: string; name: string; now: Started | null } | null>({
    async ask(signal) {
      const [id, name] = [loading.value, of()?.name]
      if (!id || !name) return null
      try {
        return { id, name, now: await get<Started>(inLevel(level, 'started', id), {}, signal) }
      } catch (error) {
        if (failureOf(error).code !== 'STARTED_NOT_FOUND') throw error
        return { id, name, now: null } // the console started anew: what came of it is in the names
      }
    },
    got(said) {
      if (!said) return
      const { id, name, now } = said
      if (over === id) return
      if (now) job.value = { id, now }
      if (now && !now.ended) return
      over = id
      if (now) saw(id)
      const why = now && failureIn(now)
      if (now?.status === 'cancelled') tell(isOffered(name) ? 'Cancelled: the names from before are still offered' : 'Cancelled: no name is kept')
      else if (why) failed.set(name, why)
      void rests(name, id)
    },
    every: () => (loading.value ? 1000 : null),
    turn: () => (loading.value ? going.value ? turn() : atOnce() : undefined),
    key: () => loading.value,
    own: 'failure', // it is asked again, and the button goes on to say that it loads
  })
  /** How many names it has read; null while nobody knows. */
  const soFar = computed(() => {
    const { tables: read } = going.value?.report ?? {}
    return typeof read === 'number' ? read : null
  })

  const question = shallowRef<Question | null>(null)
  const sending = (its: Of, said: boolean) => ({ once: crypto.randomUUID(), runs, ...(its.production && { yes: yeses.idOf(its.name), said }) })
  /** What the console said of production: true when it asks first. */
  function asksFirst(its: Of, begun: Begun, table: string | null, again: () => void): boolean {
    if (begun.yes || its.production) yeses.takes(its.name, begun.yes)
    question.value = begun.asks.length ? { on: its.name, said: begun.asks.join(' '), holds: begun.yes?.holds_s ?? 0, table, again } : null
    return begun.asks.length > 0
  }
  /** `said`: its reader said yes to the question about it. */
  async function load(said = false): Promise<void> {
    const its = of()
    if (!its || starting.value || loading.value) return
    starting.value = true
    failed.delete(its.name)
    question.value = null
    try {
      const begun = await post<Begun>(at(its.name, 'load'), sending(its, said))
      if (!asksFirst(its, begun, null, () => void load(true))) all.set(its.name, { ...(all.get(its.name) ?? NONE), loading: begun.started })
    } catch (error) {
      failed.set(its.name, failureOf(error))
      if (said) void yeses.end(its.name).catch(() => undefined)
    } finally {
      starting.value = false
    }
  }
  async function cancel(): Promise<void> {
    const run = going.value?.run_id
    if (run) await attempt(() => post(inLevel(level, 'runs', run, 'cancel')))
  }
  async function forget(): Promise<void> {
    const name = of()?.name
    if (!name) return
    await attempt(async () => {
      const { forgotten } = await post<{ forgotten: number }>(at(name, 'forget'))
      all.set(name, NONE)
      tell(`Forgot the names of ${tablesOf(forgotten)} of ${visible(name)}`)
    })
    void look()
  }

  // -- the columns of a table ---------------------------------------------------------------------

  /** Those that are being read, and why others could not be: a dot does not try these again. */
  const columns = shallowReactive(new Map<string, typeof READING | Issue>())
  const keyOf = (name: string, table: ProfileTable) => `${name} ${table.number}`
  async function wants(table: ProfileTable, asked: boolean, said = false): Promise<void> {
    const its = of()
    if (!its || notActive(level)) return
    const key = keyOf(its.name, table)
    if (columns.get(key) === READING) return
    if (!asked && (columns.has(key) || (its.production && !yeses.until(its.name)))) return
    question.value = null
    columns.set(key, READING)
    const isRead = () => all.get(its.name)?.tables.find(({ number: its }) => its === table.number)?.columns !== null
    try {
      const begun = await post<Begun>(at(its.name, 'columns'), { table: table.number, ...sending(its, said) })
      if (asksFirst(its, begun, called(table), () => { void wants(table, true, true); void nextTick(offer) })) return void columns.delete(key)
      const why = begun.started ? failureIn(await follow(level, begun.started, ({ ended }) => ended)) : null
      if (why) return void columns.set(key, why)
      await look()
      if (isRead() || of()?.name !== its.name) columns.delete(key)
      else columns.set(key, unread.value ?? new Failure({ code: 'NOT_SAID', message: 'the console did not say them' }))
    } catch (error) {
      const why = failureOf(error)
      columns.set(key, why)
      if (why.code === 'NAMES_CHANGED') void look() // another page loaded them again, or forgot them
      if (said) void yeses.end(its.name).catch(() => undefined)
    }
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
  /** What the box offers, in a line. */
  const offers = computed(() => {
    const [its, { count = 0, more = false } = NONE] = [of(), kept.value ?? NONE]
    return its && count && tables.value.length ? `Names of ${more ? 'the first ' : ''}${tablesOf(count)} of ${visible(its.name)}` : undefined
  })
  const failure = computed(() => failed.get(of()?.name ?? '') ?? null)
  return { kept, tables, says, offers, unread, failure, starting, loading, soFar, going, question, isPersonal, load, cancel, forget, wants }
}
