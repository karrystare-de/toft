// The calls that this console's pages started, in every level, followed to their end wherever the
// reader is by then, and after a reload. One question asks for all of them (`/api/calls`), and
// whoever waits for one hears of it here, so that a page asks once a second at most, however many
// run (`turn`). What a call answered is asked for by the page that waits for it: once as it began,
// since many have ended by then, and once it ended. That page says how it ended, in any tab, and
// else a notice does (`tellEnds`), until one of them was seen.
import { onBeforeUnmount, onMounted, shallowRef, watch } from 'vue'
import { get, inLevel, type Issue, post, sayLast } from './api'
import { type End, endOf, type Ended, isZip, NAMED } from './ends'
import { labelOf } from './levels'
import { hide, notice, showEnds, wordsBy } from './notices'
import { staySure } from './recognise'
import type { Made } from './screens/tools/zips'
import { hearCalls, type Run } from './undos'

export interface Call {
  id: string
  level: string
  operation: string
  dry_run: boolean
  /** Its run, as soon as history has it. */
  run_id: string | null
  began_at: string
  status: string
  /** Why it failed: the console says the code alone, as every level's pages ask. The words come from
   * the run, on a page of its own level (`askWhy`). */
  error: { code: string; message?: string; hint?: string | null } | null
  /** Bytes copied, and of how many, while it copies something large. */
  progress: { done: number; total: number } | null
  /** It waits for a program, which a cancel ends. */
  can_cancel: boolean
  /** What it changed, once it ended. */
  runs_made?: Run[]
}

const GAP = 1000 // ms between two questions about calls
/** `first`: ms until the first question about a call that was just started, as many have ended by then.
 * A test, in which no time passes by itself, has it asked at once. */
export const pace = { first: 250 }
const IDLE = 10_000 // ms while none runs: another tab may start one
const AWAY = 5000 // ms while nobody sees the page: its tab still says how many run
const AFTER_FAILURE = 5000
const OTHERS = 2500 // ms: until then the page that waits for a call, in whatever tab, says how it ended
const COUNTS = 2000 // ms: one that ends before that never shows in the tab's title

const RUNNING = 'running'
const pause = (ms: number) => new Promise<void>((over) => setTimeout(over, ms))

// -- one question a second ----------------------------------------------------------------------

let last = -Infinity
let line = Promise.resolve()
/** Wait for the turn to ask the console how the calls go: whoever asks. */
export function turn(): Promise<void> {
  line = line.then(async () => {
    for (let wait = GAP; wait > 0;) {
      wait = last + GAP - performance.now()
      if (wait > 0) await pause(wait)
    }
    last = performance.now()
  })
  return line
}
/** The same for what is asked once of each call: as it was just started, and (`ended`) as it ended.
 * That waits for no other call, and the next question waits for it. */
export async function atOnce(ended = false): Promise<void> {
  if (!ended && pace.first) await pause(pace.first)
  last = performance.now()
}

// -- the one that asks --------------------------------------------------------------------------

const calls = shallowRef<Call[]>([]) // those that run, and those that ended and nobody has seen
const endedAt = new Map<string, number>() // when this page first heard it
const seen = new Set<string>() // those the console is told of
let toSee = new Set<string>() // those it is not told of yet
let asking = 0 // which page asks: a test begins anew
let on = false
let busy = false // a question is asked, or waits for its turn
let timer: number | undefined
let due = Infinity
let titled = -Infinity // when a call that just began here shows in the title, if it still runs
let here: () => string | null = () => null
let open: (level: string | null, ...path: string[]) => unknown = () => undefined
/** What a notice says of a zip whose page is gone, and what it does: `zips.ts` has it, which asks here itself. */
type OfZip = (level: string, zip: Made, open: () => unknown) => (here: string | null) => End
let ofZip: OfZip | undefined

/** When to ask again: null when nobody sees the page and nothing runs. A call that a page asks for
 * itself, as it does while it is seen, is not asked for here too. */
function again(): number | null {
  const soon = waiting.size > 0 || performance.now() < titled || (!document.hidden && toSee.size > 0) || calls.value.some(({ id, status }) =>
    status === RUNNING ? document.hidden || !claimed.has(id) : performance.now() - (endedAt.get(id) ?? 0) <= OTHERS)
  if (document.hidden) return soon ? AWAY : null
  return soon ? GAP : IDLE
}
function plan(ms: number): void {
  const at = performance.now() + ms
  if (!on || busy || at >= due) return // it is asked before that
  clearTimeout(timer)
  due = at
  timer = window.setTimeout(() => void read(), ms)
}
async function read(): Promise<void> {
  const mine = asking
  busy = true
  due = Infinity
  await turn()
  const ids = document.hidden ? [] : [...toSee]
  let failed = false
  try {
    const { calls: now } = await (ids.length ? post<{ calls: Call[] }>('/api/calls/seen', { ids }) : get<{ calls: Call[] }>('/api/calls'))
    if (mine !== asking) return
    for (const id of ids) toSee.delete(id)
    heard(now)
  } catch {
    if (mine !== asking) return
    failed = true // the shell says that the console gives no answer
    for (const one of [...waiting]) one.hear(null)
  }
  busy = false
  const next = failed ? AFTER_FAILURE : again()
  if (next !== null) plan(next)
}
function heard(now: Call[]): void {
  const before = new Map(calls.value.map((call) => [call.id, JSON.stringify(call)]))
  calls.value = now.filter(({ id }) => !seen.has(id))
  hearCalls(now)
  for (const { id, status } of now) if (status !== RUNNING && !endedAt.has(id)) endedAt.set(id, performance.now())
  for (const one of [...waiting]) {
    const call = now.find(({ id }) => id === one.id)
    if (!call || call.status !== RUNNING || JSON.stringify(call) !== before.get(call.id)) one.hear(call ?? null)
  }
  sawOnPage()
  count()
  tellEnds()
}

// -- who waits for one --------------------------------------------------------------------------

interface Waiting { id: string; hear: (call: Call | null) => void }
const waiting = new Set<Waiting>()
/** What is new of a call: that it ended, its run, or how far it is. Null when the console does not
 * say: it does not know the call, or gives no answer. */
export function news(id: string): Promise<Call | null> {
  return new Promise((over) => {
    const one: Waiting = { id, hear: (call) => { waiting.delete(one); over(call) } }
    waiting.add(one)
    plan(GAP)
  })
}
const claimed = new Map<string, number>()
/** What a call is claimed by, by its run: a page of a run does not know the call. */
export const runKey = (run: string) => `run ${run}`
/** The same by the kit that it made a zip of: the kit's page has it. */
export const zipKey = (level: string, kit: string) => `zip ${level} ${kit}`
/** The page itself shows what came of it, though it does not know the call. */
function isOnPage({ id, level, run_id: run }: Call): boolean {
  const kit = zips.get(id)?.kit
  return (!!run && claimed.has(runKey(run))) || (!!kit && claimed.has(zipKey(level, kit)))
}
const sawOnPage = () => saw(...calls.value.filter((call) => call.status !== RUNNING && isOnPage(call)).map(({ id }) => id))
/** Something on this page shows how the call goes and how it ends, so no notice does: until this
 * gives it up. */
export function claim(id: string): () => void {
  claimed.set(id, (claimed.get(id) ?? 0) + 1)
  titled = performance.now() + COUNTS
  plan(COUNTS)
  let held = true
  return () => {
    if (!held) return
    held = false
    const left = (claimed.get(id) ?? 1) - 1
    if (left) claimed.set(id, left)
    else claimed.delete(id)
    plan(GAP) // it may still run: from now on the notice says how it ends
  }
}
/** The same while a component is on the page, of each call that `ids` gives, by its id or by its run
 * (`runKey`). */
export function useClaims(ids: () => readonly (string | null | undefined)[]): void {
  const held = new Map<string, () => void>()
  watch(ids, (now) => {
    for (const id of now) if (id && !held.has(id)) held.set(id, claim(id))
    for (const [id, give] of [...held]) if (!now.includes(id) && held.delete(id)) give()
  }, { immediate: true })
  onBeforeUnmount(() => { for (const give of held.values()) give() })
}
export const useClaim = (id: () => string | null | undefined): void => useClaims(() => [id()])

/** How these ended was shown here: no notice shows it again, in any tab. While nobody sees the page
 * that is still to come. */
export function saw(...ids: string[]): void {
  for (const id of ids) if (!seen.has(id)) toSee.add(id)
  settle()
}
function shown(): void {
  settle()
  plan(document.hidden ? AWAY : 0) // a page that nobody sees asks for its own call no more
}
function settle(): void {
  if (document.hidden || !toSee.size) return
  for (const id of toSee) seen.add(id)
  calls.value = calls.value.filter(({ id }) => !seen.has(id))
  count()
  plan(GAP)
}
// the page that comes next would say it again
window.addEventListener('pagehide', () => {
  const ids = [...toSee].filter((id) => seen.has(id))
  if (ids.length) sayLast('/api/calls/seen', { ids })
})

// -- what the tab says --------------------------------------------------------------------------

interface Count { running: Call[]; failed: Call[] }
const counts = shallowRef<Count>({ running: [], failed: [] })
function count(): void {
  counts.value = {
    running: calls.value.filter((call) => call.status === RUNNING && Date.now() - Date.parse(call.began_at) >= COUNTS),
    failed: calls.value.filter((call) => call.status === 'failed'),
  }
}
/** `2 running, 1 failed`, for the tab's title: in every level, which is named when it is one, and
 * not the page's own. */
export function goingOn(level: string | null): string | null {
  const said = Object.entries(counts.value).filter(([, of]) => of.length).map(([what, of]) => {
    const levels = [...new Set((of as Call[]).map((call) => call.level))]
    const [only] = levels
    return `${of.length} ${what}${levels.length === 1 && only !== undefined && only !== level ? ` in ${labelOf(only)}` : ''}`
  })
  return said.join(', ') || null
}

// -- the notice ---------------------------------------------------------------------------------

const readOut = new Set<string>()
const whys = new Map<string, Issue | null>() // of those that failed; null when their run does not say
/** Why a call failed, as the run says in the page's own level. */
async function askWhy({ id, level, run_id: run }: Call): Promise<void> {
  const { result } = await get<{ result: { errors?: Issue[] } | null }>(inLevel(level, 'runs', run ?? ''))
  whys.set(id, result?.errors?.[0] ?? null)
}
const zips = new Map<string, Ended['zip']>() // what calls made as a zip; null when nobody can tell which
/** Which zip a call made, as it answered: a page of any level may name a kit, which is the same in each. */
async function askZip({ id, level }: Call): Promise<void> {
  const { report } = await get<{ report: Made | null }>(inLevel(level, 'started', id))
  if (report && ofZip) zips.set(id, { kit: report.kit, says: ofZip(level, report, () => open(level, 'commands', `toolkit.${report.kit}`)) })
}
const asked = new Set<string>() // calls that something is asked about just now
/** Ask what the notice needs to know of these besides, once of each; true when that is to be waited for. */
function askMore(ended: readonly Call[]): boolean {
  const mine = asking
  const failed = ended.filter(stays).slice(0, NAMED).filter(({ id, level, error, run_id: run }) => error && run && level === here() && !whys.has(id))
  const made = ended.filter((call) => isZip(call) && !zips.has(call.id))
  for (const { id } of failed) whys.set(id, null)
  for (const { id } of made) zips.set(id, null)
  const now = [...failed, ...made]
  for (const { id } of now) asked.add(id)
  void Promise.allSettled([...failed.map(askWhy), ...made.map(askZip)]).then(() => {
    if (!now.length || mine !== asking) return
    for (const { id } of now) asked.delete(id) // of one that said nothing the notice leads to its run, or to the list
    sawOnPage()
    tellEnds()
  })
  return ended.some(({ id }) => asked.has(id))
}
const stays = ({ status }: Call) => status === 'failed' || status === 'partial'
/** Say how those ended that no page waits for: in one notice, once nothing else is said. One that
 * failed stays until it is hidden, and comes back when another notice took its place. */
function tellEnds(): void {
  const mine = notice.value?.ends
  if (notice.value && !mine) return
  const unseen = new Set(calls.value.map(({ id }) => id))
  const still = (mine ?? []).filter((call) => (seen.has(call.id) || unseen.has(call.id)) && !isOnPage(call))
  const there = new Set(still.map(({ id }) => id))
  const more = calls.value.filter(({ id, status }) =>
    status !== RUNNING && !claimed.has(id) && !toSee.has(id) && !there.has(id) && performance.now() - (endedAt.get(id) ?? 0) >= OTHERS)
  if (!more.length && still.length === (mine?.length ?? 0)) return
  const all = [...still, ...more]
  if (!all.length) return hide()
  if (askMore(all)) return
  const said = (level: string | null) => endOf(all.map((call) => ({ ...call, error: whys.get(call.id) ?? call.error, zip: zips.get(call.id) })), level, (to, ...path) => open(to, ...path))
  showEnds(all, { ...said(here()), on: wordsBy(null, said) }, all.every(({ id }) => readOut.has(id)))
  for (const { id } of all) readOut.add(id)
  saw(...more.filter((call) => !stays(call)).map(({ id }) => id))
}
watch(notice, (now, before) => {
  if (now) return
  if (before?.ends) saw(...before.ends.map(({ id }) => id))
  if (calls.value.some(({ status }) => status !== RUNNING)) plan(GAP) // it is said when that has passed
}, { flush: 'sync' })

/** Follow them while the page is there: for the shell, once. `level`: the one its page is in; `to`
 * opens an address of a level; `zip`: what a notice says of one. */
export function useFollowing(level: () => string | null, to: typeof open, zip: OfZip): void {
  let rest: (() => void) | undefined
  onMounted(() => {
    rest = staySure(() => toSee.size > 0) // what was seen is told too by a page that goes before its turn
    ;[on, here, open, ofZip] = [true, level, to, zip]
    document.addEventListener('visibilitychange', shown)
    plan(GAP) // what the page itself shows is asked first
  })
  onBeforeUnmount(() => {
    rest?.()
    on = false
    due = Infinity
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', shown)
  })
}
/** For a test: a page that starts anew has heard of none. */
export function forgetCalls(): void {
  asking += 1
  last = -Infinity
  line = Promise.resolve()
  busy = false
  due = Infinity
  titled = -Infinity
  calls.value = []
  toSee = new Set()
  for (const each of [endedAt, seen, waiting, claimed, readOut, whys, zips, asked]) each.clear()
  count()
}
