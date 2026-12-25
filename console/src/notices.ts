// What the page says of what was done, one notice at a time, and how the last changes are taken back.
import { shallowRef } from 'vue'
import { type Failure, failureOf, type Issue, warningsIn } from './api'
import type { Call } from './following'
import { labelOf } from './levels'
import { type Change, inTurn, keep, type Made, newest, ofRun, others, sayMade, takenBack, type Undo } from './undos'

export interface Notice {
  text: string
  hint?: string | null
  failed?: boolean
  /** The change it tells of, when that can be taken back. Without it the notice of a change says so. */
  undo?: Change
  /** What the reader may want next, such as to open what was made. */
  act?: { label: string; run: () => unknown }
  /** What the change said besides. */
  warnings?: Issue[]
  /** The calls whose end it tells. */
  ends?: readonly Call[]
  /** It was read out before, and comes back. */
  quiet?: boolean
}

const SHOWN_MS = 6000
export const notice = shallowRef<Notice | null>(null)
let timer: number | undefined
const held = new Set<'mouse' | 'focus'>() // what is on it
let besides: Issue[] = [] // of the change that was just done: the notice of it shows them

function show(now: Notice): void {
  notice.value = { ...now, warnings: [...besides, ...now.warnings ?? []] }
  besides = []
  count()
}
/** Have it go in its time: not while the mouse or the focus is on it, nor while nobody sees the
 * page. What failed stays until it is read. */
function count(): void {
  clearTimeout(timer)
  if (notice.value && !notice.value.failed && !held.size && !document.hidden) timer = window.setTimeout(hide, SHOWN_MS)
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

/** Say something that changed nothing (`Copied`). */
export const tell = (text: string, more: Pick<Notice, 'hint' | 'act' | 'warnings'> = {}): void => show({ text, ...more })
/** Say what went wrong with something nobody waits for any more; it stays until it is read. */
export const tellFailure = (failure: Issue, act?: Notice['act']): void => show({ ...failedWith(failure), act })

/** Say how calls ended that nobody waits for on the page (`following.ts`). */
export const showEnds = (ends: readonly Call[], said: Notice, quiet: boolean): void => show({ ...said, ends, quiet })

/** After every change: what was done, with Undo when it can be undone, which Ctrl+Z does for an hour
 * after the notice went. `warnings`: what it said besides, for one that `attempt` did not make. */
export function changed(text: string, undo?: Undo, act?: Notice['act'], warnings?: Issue[]): void {
  show({ text, undo: undo && keep(text, undo), act, warnings, hint: undo ? null : "This can't be undone." })
}

/** What came of several changes when some were not made (`warnings` say why): it stays until it is
 * read. Its Undo takes back those that were. */
export const partly = (text: string, warnings: Issue[], undo?: Undo): void =>
  show({ text, warnings, undo: undo && keep(text, undo), failed: true })

/** Do a change, and say how it went: true when it was done. Its answer's warnings are shown by
 * the notice that says what was done. `refused` shows why not where the reader is, in place of
 * the notice: beside the field that was typed in, say. */
export async function attempt(change: () => Promise<unknown>, refused?: (failure: Failure) => void): Promise<boolean> {
  besides = []
  try {
    besides = warningsIn(await change())
    return true
  } catch (error) {
    const failure: Failure = failureOf(error)
    if (refused) refused(failure)
    else show(failedWith(failure))
    return false
  }
}

export function actNow(): void {
  const act = notice.value?.act
  hide()
  act?.run()
}

// the change may still be taken back once these are over: the next press tries it again
const PASSING = new Set(['CONSOLE_STOPPED', 'LEVEL_BUSY', 'LEVEL_BEING_RESTORED', 'TENANT_LOCKED'])
const sentence = (text: string) => `${text.charAt(0).toUpperCase()}${text.slice(1)}${/[.!?]$/.test(text) ? '' : '.'}`

async function takeBack(change: Change, here: string | null): Promise<void> {
  const where = change.level && change.level !== here ? ` in ${labelOf(change.level)}` : ''
  let more: unknown
  let why: Failure | undefined
  const done = await attempt(async () => (more = await change.back()), (failure) => { why = failure })
  change.over = done || !PASSING.has(why?.code ?? '')
  if (done) return show({ text: `Undone${where}: ${change.text}`, hint: typeof more === 'string' ? more : null })
  const next = change.over && newest() ? 'Ctrl+Z again takes back the change before it.' : ''
  show({ text: `Not undone${where}: ${change.text}`, hint: [sentence(why?.message ?? ''), why?.hint, next].filter(Boolean).join(' '), failed: true })
}

/** Take back what the notice tells of. */
export function undoNow(here: string | null): Promise<void> {
  const change = notice.value?.undo
  hide()
  return change ? inTurn(() => takeBack(change, here)) : Promise.resolve()
}

/** Take back the change of a run, from that run's page. */
export function undoRun(level: string, made: Made, after: () => unknown): Promise<void> {
  const change = ofRun(sayMade(made), takenBack(level, made.run_id, after), Date.parse(made.at))
  hide()
  return inTurn(() => takeBack(change, level))
}

/** Take back the newest change that can be, wherever it was made. `here`: the level of the page, in
 * which another tab may have made one since; `after` shows what there is once that is undone. */
export function undoLast(here: string | null, after: () => void): Promise<void> {
  hide()
  return inTurn(async () => {
    const unknown = here === null ? undefined : await others(here, after).then(() => undefined, failureOf)
    const change = newest()
    if (change) return takeBack(change, here)
    if (unknown) return show(failedWith(unknown))
    tell(here === null ? 'Nothing to undo' : `Nothing to undo in ${labelOf(here)}`, {
      hint: 'Ctrl+Z takes back the last ten changes of an hour. A run that can still be undone has Undo on its page.',
    })
  })
}
