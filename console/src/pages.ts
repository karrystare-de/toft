// What is pinned in a level and what was opened last there (`artifacts.pages`), things and pages alike: one
// list of each, whoever shows some of it, and one question for them all.
import { computed, onBeforeUnmount, shallowReactive } from 'vue'
import { alsoSaid, type Failure, failureOf, get, inLevel, onUnsure, warningsIn } from './api'
import { usePoll } from './poll'
import { onChanged } from './undos'

/** A thing by the id of its artifact, or a page by its address after the level, with its filters. */
export interface Kept {
  id: string | null
  page: string | null
  /** An artifact's type; else `screen`, `list` (one with a filter), `run`, `day`, `week`, `tenant`, `operation`. */
  type: string
  name: string
  status: string
  kind: string | null
  /** For good: it is in no list, and not in the trash. Only a pin of it is still here. */
  gone: boolean
  at: string
}
export interface Pin extends Kept {
  /** Given to a list with a filter, in place of its `title`. */
  own_name: string | null
  title: string
  /** From 1. */
  place: number
}
/** `day`: when, as this computer counts days. `pinned`: it is among the pins too. Only who asks `by_day` has such
 * a one, and the same page again on another day; else each is here once, at its newest time. */
export interface Recent extends Kept { day: string; pinned: boolean }
/** `opened`: how many there are `by_day`, whatever is asked for: what the line "All of them" leads to. */
export interface Pages { pins: Pin[]; recent: Recent[]; opened: number }

/** What one is, in a word; '' for one that went before this level kept that of a pin. */
export const sortOf = ({ kind, type }: { kind: string | null; type: string }): string => kind ?? (type === '-' ? '' : type)
/** What is to know of one before it is opened; '' for one in use. */
export const stateOf = ({ status, gone }: { status: string; gone?: boolean }): string => (gone ? 'gone' : status === 'active' ? '' : status)

const MOST = 20 // of Recent, of which the lists show eight that are not open now
const AGAIN = 30_000 // ms, as another tab and a terminal change them too
const NEW = 2000 // ms: one that was told so lately is not asked for again
const WAIT = 250 // ms that a page waits for them at most

/** What the server said of a level last: `at` then, to this `question`. `failure`: why it did not say it since. */
interface Heard { pages: Pages | null; at: number; question: number; failure: Failure | null }
const NOTHING: Heard = { pages: null, at: 0, question: 0, failure: null }
const known = shallowReactive(new Map<string, Heard>()) // by the level
/** What is asked now, by the level: there is one question for all who wait for it. */
const coming = new Map<string, { question: number; over: Promise<void> }>()
let asked = 0 // how many questions there were, of all levels
let before = 0 // so many of them were asked before something changed: what is said to those is old
const users = shallowReactive(new Set<() => string | null>()) // who shows some of them, by the level of each
const shown = (): string[] => [...new Set([...users].flatMap((level) => level() ?? []))]
const heardOf = (level: string | null): Heard => known.get(level ?? '') ?? NOTHING

/** What is known of the lists of `level` now, without asking. */
export const pagesOf = (level: string | null): Pages | null => heardOf(level).pages
async function ask(level: string, question: number): Promise<void> {
  const isOld = () => question <= before && !!pagesOf(level) // something changed since, and what is known stays
  try {
    const pages = await get<Pages>(inLevel(level, 'pages'), { limit: MOST })
    if (!isOld()) known.set(level, { pages, at: performance.now(), question, failure: null })
  } catch (error) {
    if (isOld()) return
    known.set(level, { ...heardOf(level), failure: failureOf(error) })
    throw error
  } finally {
    if (coming.get(level)?.question === question) coming.delete(level)
  }
}
/** Over once the lists of `level` are known as they are now: nothing changed since they were asked for, that this
 * page knows of, and that was no longer ago than `old` ms. It fails when they can't be told. */
async function sure(level: string, old = Infinity): Promise<void> {
  const isSure = ({ question, at }: Heard) => question > before && performance.now() - at < old
  while (!isSure(heardOf(level))) {
    const there = coming.get(level)
    if (!there || there.question <= before) coming.set(level, { question: ++asked, over: ask(level, asked) })
    await coming.get(level)?.over
  }
}
/** The same of each level that shows, for who has nothing to say of what went wrong. */
const allSure = () => Promise.all(shown().map((level) => sure(level).catch(() => undefined)))

/** Something changed that the lists may show: each that shows is asked for again, and any other as it shows next. Of
 * which level it was is asked of nobody, as a level shows things of Personal too. Over once they are known. */
export function lookAgain(): Promise<unknown> {
  before = asked
  return allSure()
}
/** After each change of this page and each Undo, whichever page made it, and when nobody can say what came of one.
 * Who waits for the lists has asked for them by then. */
function lookSoon(): void {
  before = asked
  window.setTimeout(allSure)
}
onChanged(lookSoon)
onUnsure(lookSoon)
/** For a test: a page that starts anew knows nothing. */
export const forgetPages = (): void => { known.clear(); coming.clear() }

/** Ask for the lists of a level as a page opens there, so what is drawn first has them and nothing in the menu moves
 * as they come. The page waits a moment for that and no longer, whatever the level has to do: a level answers one
 * question after the other, so they are asked for once it is known how the menu was left, and never before. */
export async function awaitPages(level: string): Promise<void> {
  const late = new Promise<void>((done) => { window.setTimeout(done, WAIT) })
  await Promise.race([sure(level, NEW).catch(() => undefined), late]) // who shows them says what is wrong
}

/** The lists of `level` (none in Global), for as long as the caller shows something of them; null until they are
 * known. `failure`: why they can't be told now. */
export function usePages(level: () => string | null) {
  users.add(level)
  onBeforeUnmount(() => { users.delete(level) })
  return {
    pages: computed(() => pagesOf(level())), failure: computed(() => heardOf(level()).failure),
    warnings: computed(() => warningsIn(pagesOf(level()))),
  }
}
/** For the whole page, which is at `level`: ask for the lists of each level that shows, now and again and at once as
 * its reader comes back from another tab. The menu may be folded: G and the number of a pin go by them too. */
export function useLists(level: () => string | null): void {
  usePages(level)
  usePoll({
    ask: async (signal) => {
      const levels = shown()
      await Promise.all(levels.map((one) => sure(one, NEW)))
      alsoSaid(signal, levels.flatMap((one) => warningsIn(pagesOf(one))))
    },
    got: () => undefined,
    every: () => AGAIN, whenShown: true, key: () => shown().join(' '), own: 'failure',
  })
}
