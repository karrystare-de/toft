// The last changes that can be taken back, the newest first: those that this page made, wherever its
// reader is by now, and those that another tab made in the level, or this one before it was loaded
// again (`others`). They are in this page's memory alone, as what a change says names things.
import { Failure, get, inLevel, post } from './api'
import { startedAt } from './time'

/** How a change is taken back. */
export interface Undo {
  /** Where it was made, and is taken back; null for one of no level, such as archiving a tenant. */
  level: string | null
  /** The run that made it, when `changes/RUN_ID/undo` takes it back. */
  run?: string
  /** It throws CHANGED_SINCE once something later changed the same. A text that it gives is said of
   * it: what of the change stays, and why. */
  back: () => Promise<unknown>
}
/** One that was made, in words. `over`: it was taken back, or can't be any more. */
export interface Change extends Undo { text: string; at: number; over: boolean }

const MOST = 10
const HOUR = 3_600_000 // ms, as long as toft keeps what a change replaced
let last: Change[] = []

/** Keep a change among the last ones, unless its run is there already. */
export function keep(text: string, undo: Undo, at = Date.now()): Change {
  const there = undo.run && last.find(({ run }) => run === undo.run)
  if (there) return there
  const change = { ...undo, text, at, over: false }
  // those that are over count too: ten presses go no further back than ten changes
  last = [change, ...last].sort((a, b) => b.at - a.at).slice(0, MOST)
  return change
}
/** The newest that can still be taken back. */
export const newest = (): Change | undefined => last.find(({ over, at }) => !over && Date.now() - at < HOUR)
let undoing: Promise<void> = Promise.resolve()
/** Take back one after the other: of two quick presses, the second is for the change before. */
export const inTurn = (work: () => Promise<void>): Promise<void> => (undoing = undoing.then(work))
export function forgetChanges(): void {
  last = []
  undoing = Promise.resolve()
}

/** The change of a run, for that run's page: the one there is, or one to take back once, which no
 * press of Ctrl+Z goes to. */
export const ofRun = (text: string, undo: Undo, at: number): Change =>
  last.find(({ run }) => run === undo.run) ?? { ...undo, text, at, over: false }

/** Why a change that something later has changed is not taken back. */
export const changedSince = (why: string): Failure => new Failure({
  code: 'CHANGED_SINCE', message: `it can't be undone any more: ${why}`,
  hint: 'Undo takes back one change and no later one, so nothing was changed. Change it as you want it now.',
})

/** What the level says of a run that changed something. */
export interface Made { run_id: string; operation: string; about: string | null; at: string }
export const sayMade = ({ operation, about, at }: Omit<Made, 'run_id'>): string =>
  `${operation}${about ? ` of ${about}` : ''}, at ${startedAt(at)}.`
/** What takes a change back that a run made and that toft kept for it. */
export const takenBack = (level: string, run: string, after: () => unknown): Undo =>
  ({ level, run, back: () => post(inLevel(level, 'changes', run, 'undo')).finally(after) })

/** Keep those of `level` too that this page did not make, and let go of those that it knows and that
 * can't be taken back any more: another tab did, or its run's page. `after` shows what there is
 * once one of them was taken back. */
export async function others(level: string, after: () => void): Promise<void> {
  const known = last.filter((one) => one.level === level && one.run) // not one made while it asks
  const { changes } = await get<{ changes: Made[] }>(inLevel(level, 'changes'))
  const left = new Set(changes.map(({ run_id }) => run_id))
  for (const one of known) one.over ||= !left.has(one.run ?? '')
  for (const made of changes) keep(sayMade(made), takenBack(level, made.run_id, after), Date.parse(made.at))
}
