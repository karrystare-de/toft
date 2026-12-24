import { shallowRef } from 'vue'
import { type Failure, failureOf, type Issue, warningsIn } from './api'

export interface Notice {
  text: string
  hint?: string | null
  failed?: boolean
  /** How to take the change back, when it can be. Without it the notice of a change says so. A text
   * that it gives is said with "Undone.": what of the change stays, and why. */
  undo?: () => Promise<unknown>
  /** What the reader may want next, such as to open what was made. */
  act?: { label: string; run: () => unknown }
  /** What the change said besides. */
  warnings?: Issue[]
}

const SHOWN_MS = 6000
export const notice = shallowRef<Notice | null>(null)
let timer: number | undefined
let besides: Issue[] = [] // of the change that was just done: the notice of it shows them

function show(now: Notice): void {
  clearTimeout(timer)
  notice.value = { ...now, warnings: [...besides, ...now.warnings ?? []] }
  besides = []
  // what failed stays until it is read
  if (!now.failed) timer = window.setTimeout(hide, SHOWN_MS)
}

export function hide(): void {
  clearTimeout(timer)
  notice.value = null
}

const failedWith = ({ message, hint }: Issue): Notice => ({ text: message, hint, failed: true })

/** Say something that changed nothing (`Copied`). */
export const tell = (text: string, more: Pick<Notice, 'hint' | 'act' | 'warnings'> = {}): void => show({ text, ...more })
/** Say what went wrong with something nobody waits for any more; it stays until it is read. */
export const tellFailure = (failure: Issue, act?: Notice['act']): void => show({ ...failedWith(failure), act })

/** After every change: what was done, with Undo when it can be undone. `warnings`: what it said
 * besides, for one that `attempt` did not make. */
export function changed(text: string, undo?: () => Promise<unknown>, act?: Notice['act'], warnings?: Issue[]): void {
  show({ text, undo, act, warnings, hint: undo ? null : "This can't be undone." })
}

/** What came of several changes when some were not made (`warnings` say why): it stays until it is
 * read. Its Undo takes back those that were. */
export const partly = (text: string, warnings: Issue[], undo?: () => Promise<unknown>): void => show({ text, warnings, undo, failed: true })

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

export async function undoNow(): Promise<void> {
  const undo = notice.value?.undo
  if (!undo) return
  hide()
  let more: unknown
  if (await attempt(async () => { more = await undo() })) show({ text: 'Undone.', hint: typeof more === 'string' ? more : null })
}
