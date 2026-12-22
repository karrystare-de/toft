import { shallowRef } from 'vue'
import { type Failure, failureOf, type Issue, warningsIn } from './api'

export interface Notice {
  text: string
  hint?: string | null
  failed?: boolean
  /** How to take the change back, when it can be. Without it the notice of a change says so. */
  undo?: () => Promise<unknown>
  /** What the change said besides. */
  warnings?: Issue[]
}

const SHOWN_MS = 6000
export const notice = shallowRef<Notice | null>(null)
let timer: number | undefined
let besides: Issue[] = [] // of the change that was just done: the notice of it shows them

function show(now: Notice): void {
  clearTimeout(timer)
  notice.value = { ...now, warnings: besides }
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
export const tell = (text: string): void => show({ text })

/** After every change: what was done, with Undo when it can be undone. */
export function changed(text: string, undo?: () => Promise<unknown>): void {
  show({ text, undo, hint: undo ? null : "This can't be undone." })
}

/** Do a change, and say how it went: true when it was done. Its answer's warnings are shown by
 * the notice that says what was done. */
export async function attempt(change: () => Promise<unknown>): Promise<boolean> {
  besides = []
  try {
    besides = warningsIn(await change())
    return true
  } catch (error) {
    const failure: Failure = failureOf(error)
    show(failedWith(failure))
    return false
  }
}

export async function undoNow(): Promise<void> {
  const undo = notice.value?.undo
  if (!undo) return
  hide()
  if (await attempt(undo)) show({ text: 'Undone.' })
}
