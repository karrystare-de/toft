// What the page says of what was done, one notice at a time.
import { shallowRef } from 'vue'
import { type Failure, failureOf, type Issue, sending, warningsIn } from './api'
import type { Call } from './following'
import { labelOf } from './levels'
import { type Change, isAway, keep, once, sayOf, type Undo } from './undos'

export interface Words {
  text: string
  hint?: string | null
  /** What the change said besides. */
  warnings?: Issue[]
}
export interface Notice extends Words {
  failed?: boolean
  /** Its words on a page of level `here`, when they are not the same on every page: a level's own
   * names are said in that level alone. */
  on?: (here: string | null) => Words
  /** The change it tells of, when that can be taken back. Without it the notice of a change says so. */
  undo?: Change
  /** What the reader may want next, such as to open what was made. */
  act?: { label: string; run: () => unknown }
  /** The calls whose end it tells. */
  ends?: readonly Call[]
  /** It is not read out: it was before, and comes back, or another follows at once. */
  quiet?: boolean
  /** It waits for what it tells of, or for its reader, and does not go by itself. */
  stays?: boolean
}

const SHOWN_MS = 6000
export const notice = shallowRef<Notice | null>(null)
let timer: number | undefined
const held = new Set<'mouse' | 'focus'>() // what is on it
let besides: Issue[] = [] // of the change that was just done: the notice of it shows them

/** Show it in the place of the one there is. That of calls that ended comes back after it. */
export function show(now: Notice): void {
  notice.value = now
  count()
}
/** What the change that was just done said besides, with `more` that its page knows. */
function withBesides(more: Issue[] = []): Issue[] {
  const all = [...besides, ...more]
  besides = []
  return all
}
/** Have it go in its time: not while the mouse or the focus is on it, nor while nobody sees the
 * page. What failed stays until it is read. */
function count(): void {
  clearTimeout(timer)
  const { value: now } = notice
  if (now && !now.failed && !now.stays && !held.size && !document.hidden) timer = window.setTimeout(hide, SHOWN_MS)
}
document.addEventListener('visibilitychange', count)
/** The mouse or the focus is on the notice now, or has left it. */
export function hold(by: 'mouse' | 'focus', on: boolean): void {
  if (on) held.add(by)
  else held.delete(by)
  count()
}

export function hide(): void {
  held.clear() // it is gone from under them
  notice.value = null
  count()
}

const failedWith = ({ message, hint }: Issue): Notice => ({ text: message, hint, failed: true })

type More = Pick<Notice, 'hint' | 'act' | 'warnings'>
/** Say something that changed nothing (`Copied`). */
export const tell = (text: string, more: More = {}): void => show({ text, ...more, warnings: withBesides(more.warnings) })
/** Say what went wrong with something nobody waits for any more; it stays until it is read. */
export const tellFailure = (failure: Issue, act?: Notice['act']): void => show({ ...failedWith(failure), act, warnings: withBesides() })

/** The same of something whose page was left: `what` was not `done`, or as `not` says that. When what
 * the console answered got lost, nobody can tell that it was not. */
export const tellNotDone = (failure: Issue, what: string, done: string, not = `${what} was not ${done}`, act?: Notice['act']): void =>
  tellFailure({ ...failure, message: `${failure.unsure ? `${what} may be ${done} or not` : not}: ${failure.message}` }, act)

/** Say how calls ended that nobody waits for on the page (`following.ts`). */
export const showEnds = (ends: readonly Call[], said: Notice, quiet: boolean): void => show({ ...said, ends, quiet, warnings: withBesides(said.warnings) })

/** The words of a change, and in another level than its own only what was done there and when. */
const wordsOf = (change: Change, words: Words, away: string | null) => (here: string | null): Words =>
  (isAway(change, here) ? { text: `In ${labelOf(change.level ?? '')}: ${sayOf(change, here)}`, hint: away } : words)

/** After every change: what was done, with Undo when it can be undone, which Ctrl+Z does for an hour
 * after the notice went. `undo`: what `takenBack` makes of the change's answer; without it nothing is
 * known of the change. `hint`: what else the reader may want to know now. `warnings`: what it said
 * besides, for one that `attempt` did not make. */
export function changed(text: string, undo: Undo | undefined, { hint, act, warnings }: More = {}): void {
  const change = undo && keep(text, undo)
  const never = change?.undoable ? null : "This can't be undone."
  const words = { text, hint: [hint, never].filter(Boolean).join(' ') || null, warnings: withBesides(warnings) }
  show({ ...words, on: change && wordsOf(change, words, never), undo: change?.undoable ? change : undefined, act })
}

/** Say what another page changed in what shows here, with an `undo` for as long as the notice is there:
 * no later press comes to it, so the notice waits for its reader. */
export const heard = (text: string, undo: Undo): void =>
  show({ text, hint: 'Undo has back what was here, for as long as this shows.', undo: once(text, undo), stays: true })

/** What came of several changes when some were not made (`warnings` say why): it stays until it is
 * read. Its Undo takes back those that were. */
export function partly(text: string, warnings: Issue[], undo?: Undo): void {
  const change = undo && (undo.undoable || undo.runs.length) ? keep(text, undo) : undefined
  const words = { text, warnings: withBesides(warnings) }
  const on = change && wordsOf(change, words, `Not all of it was done: a page of ${labelOf(change.level ?? '')} says why here.`)
  show({ ...words, on, undo: change?.undoable ? change : undefined, failed: true })
}

/** Do a change, and say how it went: true when it was done. Its answer's warnings are shown by
 * the notice that says what was done. `refused` shows why not where the reader is, in place of
 * the notice: beside the field that was typed in, say. */
export async function attempt(change: () => Promise<unknown>, refused?: (failure: Failure) => void): Promise<boolean> {
  besides = []
  try {
    besides = warningsIn(await sending(change()))
    return true
  } catch (error) {
    const failure: Failure = failureOf(error)
    if (refused) refused(failure)
    else show(failedWith(failure))
    return false
  }
}

/** Offer `act` no more, as what it would act on is gone from the page; what was said stays. */
export function withdraw(act: Notice['act']): void {
  if (act && notice.value?.act === act) notice.value = { ...notice.value, act: undefined, quiet: true }
}
export function actNow(): void {
  const act = notice.value?.act
  hide()
  act?.run()
}
