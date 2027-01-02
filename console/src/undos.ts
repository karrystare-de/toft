// The changes that Ctrl+Z goes back through: those that this page made, in any level, and in the
// level it shows those of another tab too, or of this one before it was loaded again. The console
// knows them by their runs (`GET changes`), and takes one back by them alone; what the page keeps of
// them is in its memory only, as what a change says names things.
import { Failure, failureOf, get, inLevel, onAnswer } from './api'
import { labelOf } from './levels'
import { number, type Whole } from './text'
import { timed } from './time'

/** A run that changed something, as the answer it was made for tells of it (`runs_made`). */
export interface Run { run_id: string; level: string | null; operation: string; at: string; undoable: boolean }
export interface Told { runs_made?: readonly Run[] | null }
type Step = () => Promise<Record<string, unknown>>

/** A change, and how it is taken back. */
export interface Undo {
  /** Where it was made, and is taken back; null for one of no level, such as archiving a tenant. */
  level: string | null
  /** The runs it was made of, which go back together or not at all. A change that is in this page's
   * memory alone has none. */
  runs: readonly Run[]
  /** What a change in this page's memory alone is called in other levels, as it has no operation. */
  away?: string
  undoable: boolean
  /** Take it back: `undo` has the console do that. A text that it gives is said of it: what of the
   * change stays, and why. */
  back: (undo: Step) => Promise<unknown>
}
export interface Change extends Undo {
  /** What was done, in the words of the page that did it. */
  text: string | null
  /** What it was of, when the console names it. */
  about: string | null
  /** How many more it was of than that one. */
  others?: number
  at: number
  /** Whether this page made it. */
  own: boolean
  /** It was taken back, or can't be any more. */
  over: boolean
  /** Its reader was told that it can't be taken back: the next press goes past it. */
  told: boolean
  /** Something else is typed in its place now: a press goes past it until that went too. */
  waits: boolean
  /** When its undo was asked for whose answer got lost. Until the console says what came of that, a
   * press is about this change and no other, but for one that was made since. */
  asked?: number
  /** Its reader was told what may be lost with it, and that the next press takes it back all the same. */
  sure: boolean
}

const MOST = 10
const HOUR = 3_600_000 // ms, as long as toft keeps what a change replaced
let known: Change[] = []
const idsOf = ({ runs }: Undo) => runs.map(({ run_id }) => run_id)
const has = (change: Undo, run: string) => change.runs.some(({ run_id }) => run_id === run)
const unsaid = { text: null, about: null, own: true, over: false, told: false, waits: false, sure: false }
const alone: Undo['back'] = (undo) => undo()

/** What takes back what was made in `level` (null: of no level, as a tenant itself) for `answer`, for `changed` to
 * say: every change that a page makes gives its answer here, also one that nothing takes back. `then` shows what
 * there is after an undo, done or not; `within` is around it, for what the page itself has to do. */
export function takenBack(level: string | null, answer: Told, then: () => unknown = () => undefined, within: Undo['back'] = alone): Undo {
  const runs = answer.runs_made ?? []
  return {
    level: runs[0] ? runs[0].level : level, runs, undoable: runs.length > 0 && runs.every(({ undoable }) => undoable),
    back: (undo) => within(undo).finally(then),
  }
}
/** A change of what is in this page alone, such as a text that was typed and is not saved. `away`: what it is
 * called in other levels, which names nothing (`what was typed was discarded`). */
export const inPage = <const Away extends string>(level: string, away: Away & Whole<Away>, back: () => Promise<unknown>): Undo => (
  { level, runs: [], away, undoable: true, back })

/** Keep what this page did, in its words. */
export function keep(text: string, undo: Undo): Change {
  const at = undo.runs.length ? Math.max(...undo.runs.map((run) => Date.parse(run.at))) : Date.now()
  const change = { ...unsaid, ...undo, text, at }
  for (const one of known) one.waits = false // what is typed may have been saved or thrown away by this
  known = [change, ...known.filter((one) => !idsOf(one).some((run) => has(change, run)))]
  return change
}
/** What came of another page, and was not done here: Undo takes it back while its notice shows, and no
 * later press comes to it. So one that is refused is not tried again. */
export const once = (text: string, { back, ...undo }: Undo): Change => ({
  ...unsaid, ...undo, text, own: false, at: Date.now(),
  back: (step) => back(step).catch((error: unknown) => Promise.reject(Object.assign(failureOf(error), { over: true }))),
})
const told: (() => void)[] = []
/** Have `hear` told each time the console says that this page changed something, in whatever level, or took a change
 * back: the one place where what shows names of things hears of it (`pages.ts`), whichever page made it. */
export const onChanged = (hear: () => void): void => { told.push(hear) }
export const isChanged = (): void => { for (const hear of told) hear() }

const begun = new Set<string>() // the calls that this page started
/** Keep what an answer says was changed, before the page finds the words for it. `path`: what was asked. */
function hear(said: unknown, path = ''): void {
  const { runs_made: runs, started } = (said ?? {}) as Told & { started?: unknown }
  if (typeof started === 'string') begun.add(started)
  let isNew = path.endsWith('/undo') // one that was only started is told of once it ended (`undoing.ts`)
  for (const run of runs ?? []) {
    const there = known.find((one) => has(one, run.run_id))
    isNew ||= !there?.own
    if (there) there.own = true
    else known = [{ ...unsaid, level: run.level, runs: [run], undoable: run.undoable, back: alone, at: Date.parse(run.at) }, ...known]
  }
  if (isNew) isChanged()
}
onAnswer(hear)
/** The same of calls that ended, when this page started them: another tab's are that tab's. */
export function hearCalls(calls: readonly ({ id: string } & Told)[]): void {
  for (const call of calls) if (begun.has(call.id)) hear({ runs_made: call.runs_made })
}

/** What the console says of a change in a level. */
export interface Listed { run_id: string; operation: string; about: string | null; others?: number; at: string; undoable: boolean }
/** All that a press goes back through, the newest first. It fails when the level can't say what was
 * changed in it: something newer may be there. */
export async function changesFrom(here: string | null): Promise<Change[]> {
  const listed = new Map<string, Listed>()
  if (here !== null) {
    const before = new Set(known) // one that is made meanwhile may be missing in the answer
    const { changes } = await get<{ changes: Listed[] }>(inLevel(here, 'changes'))
    for (const one of changes) listed.set(one.run_id, one)
    for (const one of known) if (one.level === here && one.runs.length && before.has(one) && !one.asked) learn(one, listed)
    const found = changes.filter(({ run_id }) => !known.some((one) => has(one, run_id)))
    known = [...known, ...found.map(({ about, others, ...run }): Change => (
      { ...unsaid, level: here, runs: [{ ...run, level: here }], undoable: run.undoable, back: alone, about, others, at: Date.parse(run.at), own: false }))]
  }
  known = known.filter(({ at, asked }) => asked || Date.now() - at < HOUR)
  return known.filter((one) => one.own || one.asked || idsOf(one).some((run) => listed.has(run))).sort((a, b) => (b.asked ?? b.at) - (a.asked ?? a.at))
}
/** Now, and no earlier than any change that the page knows: what is newer was made after this. */
export const asOfNow = (): number => Math.max(Date.now(), ...known.map(({ at }) => at))
/** Nobody can tell whether `change` was taken back: the next press is about it, wherever its undo was
 * asked for. */
export function doubt(change: Change): void {
  change.asked = asOfNow()
  if (!known.includes(change)) known = [change, ...known]
}
/** Have a change as its level says it is: one that is not listed was taken back. */
function learn(one: Change, listed: ReadonlyMap<string, Listed>): void {
  const now = idsOf(one).flatMap((run) => listed.get(run) ?? [])
  if (!now.length) {
    one.over = true
    return
  }
  one.runs = one.runs.filter(({ run_id }) => listed.has(run_id))
  one.undoable = now.every(({ undoable }) => undoable)
  one.about = now[0]?.about ?? null
  one.others = now[0]?.others
  one.at = Math.max(...now.map(({ at }) => Date.parse(at)))
}
/** Which one the next press takes back, and what is newer, can't be taken back, and was not said yet.
 * Those that are over count too: ten presses go no further back than ten changes. */
export function nextOf(changes: readonly Change[]): { next?: Change; newer: Change[] } {
  const newer: Change[] = []
  let passed = 0
  for (const one of changes) {
    if (one.over || one.waits) passed += 1
    else if (one.undoable) return { next: one, newer }
    else if (!one.told) newer.push(one)
    if (passed >= MOST) break
  }
  return { newer }
}
/** What the next press takes back once `change` is over: the change before it, or one that was made
 * after it, when it was not the last. */
export function nextAfter(change: Change): 'before' | 'last' | null {
  const at = Math.max(...known.filter((one) => !one.over && !one.waits && one.undoable && Date.now() - one.at < HOUR).map((one) => one.at))
  return at > change.at ? 'last' : at > 0 ? 'before' : null
}
/** These runs were taken back: whatever else was made with one of them goes back without it. */
export function areBack(runs: readonly Run[]): void {
  const gone = new Set(runs.map(({ run_id }) => run_id))
  for (const one of known) {
    if (!one.runs.length) continue
    one.runs = one.runs.filter(({ run_id }) => !gone.has(run_id))
    if (!one.runs.length) one.over = true
  }
}
const onItsPage = new Map<string, Change>()
/** The change of a run, for that run's page: the one that is known, or one that no press of Ctrl+Z
 * comes to; the same when it is asked for again. */
export function ofRun(run: Run, about: string | null): Change {
  const there = known.find((one) => one.runs.length === 1 && has(one, run.run_id)) ?? onItsPage.get(run.run_id)
  if (there) return there
  const change = { ...unsaid, level: run.level, runs: [run], undoable: true, back: alone, about, at: Date.parse(run.at), own: false }
  onItsPage.set(run.run_id, change)
  return change
}

/** Whether it was made in a level that the page does not show: only there is said what it was of. */
export const isAway = ({ level }: Pick<Undo, 'level'>, here: string | null): boolean => level !== null && level !== here
/** What was done: in the page's own words, or else by which operation, on what and when (for `TimedWords`). */
export function sayOf(change: Change, here: string | null): string {
  const away = isAway(change, here)
  if (change.text && !away) return change.text
  const what = [...new Set(change.runs.map(({ operation }) => operation))].join(', ') || (change.away ?? 'something was changed') // an answer need not tell of a run
  const of = change.about && !away ? ` of ${change.about}${change.others ? ` and ${number(change.others)} more` : ''}` : ''
  return `${what}${of}, ${timed(change.at)}.`
}
export const inItsLevel = (change: Change, here: string | null): string =>
  (isAway(change, here) ? ` in ${labelOf(change.level ?? '')}` : '')

/** Why a change of what is in the page alone is not taken back: something later changed the same. */
export const changedSince = (why: string): Failure => new Failure({
  code: 'CHANGED_SINCE', message: `it can't be undone any more: ${why}`,
  hint: 'Undo takes back one change and no later one, so nothing was changed. Change it as you want it now.', over: true,
})
/** For a test: a page that starts anew made none. */
export function forgetChanges(): void {
  known = []
  onItsPage.clear()
  begun.clear()
}
