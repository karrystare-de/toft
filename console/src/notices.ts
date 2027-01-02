// What the page says of what was done, one notice at a time.
import { shallowRef } from 'vue'
import { type Failure, failureOf, type Issue, sending, warningsIn } from './api'
import type { Call } from './following'
import { labelOf } from './levels'
import type { Whole } from './text'
import { type Change, inPage, isAway, keep, once, sayOf, type Undo } from './undos'

export interface Words {
  text: string
  hint?: string | null
  /** What the change said besides. */
  warnings?: Issue[]
}
/** `elsewhere`: what it is called on other pages than those of `level`, when `label` says a name of that. */
interface Act { label: string; elsewhere?: { level: string; label: string }; run: () => unknown }
export const labelOn = ({ label, elsewhere }: Act, here: string | null): string => (elsewhere && isAway(elsewhere, here) ? elsewhere.label : label)
/** The words on a page of level `here` (null: Global). Null where the notice says what it says by itself. */
export type On = (here: string | null) => Words | null
export interface Notice extends Words {
  failed?: boolean
  /** Its words on other pages than those of the level that it is about, as a level's own names are said in that
   * level alone (`awayFrom`). Null: it names nothing, and says the same everywhere. */
  on: On | null
  /** The change it tells of, when that can be taken back. Without it the notice of a change says so. */
  undo?: Change
  /** What the reader may want next, such as to open what was made. */
  act?: Act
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

/** For a notice that says a name of something in `level` (null: of no level): on a page of another one, or of
 * Global, it says whose it is and `text`, which names nothing. */
export const awayFrom = (level: string | null, text: string, hint: string | null = null): On =>
  (here) => (isAway({ level }, here) ? { text: `In ${labelOf(level ?? '')}: ${text}`, hint } : null)
/** What such a notice says there of why something was not done, as that may say a name too. */
export const whyIn = (level: string | null): string => `A page of ${labelOf(level ?? '')} says why here.`

/** What `now` says on a page of level `here`. What the server warned of may say a name: another level's page says
 * only that there is more. */
export function wordsOn(now: Notice, here: string | null): Words {
  const there = now.on?.(here)
  if (there) return there
  const away = now.warnings?.find(({ level = null }) => isAway({ level }, here))
  if (!away) return now
  return {
    text: now.text, hint: [now.hint, `A page of ${labelOf(away.level ?? '')} says more here.`].filter(Boolean).join(' '),
    warnings: now.warnings?.filter(({ level = null }) => !isAway({ level }, here)),
  }
}

/** Why something was not done. The server's own words of that are of the level it was asked in. */
const failedWith = ({ message, hint, level = null, unsure }: Issue): Notice => ({
  text: message, hint, failed: true, on: level === null ? null : awayFrom(level, unsure ? 'something may be done or not.' : 'something was not done.', whyIn(level)),
})

type More = Pick<Notice, 'hint' | 'act' | 'warnings'>
type Elsewhere = Pick<Notice, 'on'>
/** Say something that changed nothing (`Copied`). A text that something was put into may name what one level holds: it
 * comes with `on`, its words in the others (`awayFrom`), or with null when it does not. */
export function tell<const Text extends string, const Hint extends string = ''>(text: Text & Whole<Text>, more?: Omit<More, 'hint'> & { hint?: (Hint & Whole<Hint>) | null }): void
export function tell(text: string, more: More & Elsewhere): void
export function tell(text: string, more: More & Partial<Elsewhere> = {}): void {
  show({ text, on: null, ...more, warnings: withBesides(more.warnings) })
}
/** Say what went wrong with something nobody waits for any more; it stays until it is read. A failure as it came knows
 * its level; one that words were put into comes with `on`. */
export function tellFailure(failure: Failure, act?: Notice['act'], on?: On): void
export function tellFailure(failure: Issue, act: Notice['act'], on: On | null): void
export function tellFailure(failure: Issue, act?: Notice['act'], on?: On | null): void {
  const words = failedWith(failure)
  show({ ...words, act, on: on === undefined ? words.on : on, warnings: withBesides() })
}

/** The same of something in `level` (null: of no level) whose page was left: `what` was not `done`, or as `not` says
 * that. When what the console answered got lost, nobody can tell that it was not. `rest`: what else its reader wants
 * to know, in every level. */
export function tellNotDone(
  level: string | null, failure: Issue, what: string, done: string, { not = `${what} was not ${done}`, act, rest }: { not?: string; act?: Notice['act']; rest?: string } = {},
): void {
  const { message, hint, unsure } = failure
  const withRest = (why: string | null | undefined) => [why, rest].filter(Boolean).join(' ')
  tellFailure({ ...failure, message: `${unsure ? `${what} may be ${done} or not` : not}: ${message}`, hint: withRest(hint) }, act,
    awayFrom(level, `what you sent ${unsure ? 'may be done or not' : 'was not done'}.`, withRest(whyIn(level))))
}

/** Say how calls ended that nobody waits for on the page (`following.ts`). */
export const showEnds = (ends: readonly Call[], said: Notice, quiet: boolean): void => show({ ...said, ends, quiet, warnings: withBesides(said.warnings) })

/** In another level than its own, a change says only what was done there and when. */
const wordsOf = (change: Change, hint: string | null): On => (here) => awayFrom(change.level, sayOf(change, here), hint)(here)

/** After every change: what was done, with Undo when it can be undone, which Ctrl+Z does for an hour
 * after the notice went. `undo`: what `takenBack` makes of the change's answer; without it nothing is
 * known of the change, and `on` has the words for other levels. `hint`: what else the reader may want to know now.
 * `warnings`: what it said besides, for one that `attempt` did not make. */
export function changed(text: string, undo: Undo, more?: More): void
export function changed(text: string, undo: Undo | undefined, more: More & Elsewhere): void
export function changed(text: string, undo: Undo | undefined, { hint, act, warnings, on = null }: More & Partial<Elsewhere> = {}): void {
  const change = undo && keep(text, undo)
  const never = change?.undoable ? null : "This can't be undone."
  const words = { text, hint: [hint, never].filter(Boolean).join(' ') || null, warnings: withBesides(warnings) }
  show({ ...words, on: change ? wordsOf(change, never) : on, undo: change?.undoable ? change : undefined, act })
}

const HAS_BACK = 'Undo has back what was here, for as long as this shows.'
/** Say what another page changed in what shows here, in `level`. An Undo has `back` what was here for as long as the
 * notice is there: no later press comes to it, so the notice waits for its reader. */
export function heard(text: string, level: string, back: () => Promise<unknown>): void {
  const undo = once(text, inPage(level, 'what was open there was changed elsewhere', back))
  show({ text, hint: HAS_BACK, on: awayFrom(level, 'what was open there was changed elsewhere.', HAS_BACK), undo, stays: true })
}

/** What came of several changes in `level` when some were not made (`warnings` say why): it stays until it is
 * read. Its Undo takes back those that were. */
export function partly(level: string, text: string, warnings: Issue[], undo?: Undo): void {
  const change = undo && (undo.undoable || undo.runs.length) ? keep(text, undo) : undefined
  const words = { text, warnings: withBesides(warnings) }
  show({ ...words, on: change ? wordsOf(change, `Not all of it was done. ${whyIn(change.level)}`) : awayFrom(level, 'not all of it was done.', whyIn(level)), undo: change?.undoable ? change : undefined, failed: true })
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
