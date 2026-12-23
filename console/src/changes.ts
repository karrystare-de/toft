// The changes a page makes: each a run of its own, with a notice whose Undo takes back that change
// alone (`artifacts.undo`), and one at a time.
import { onBeforeUnmount, ref, shallowRef } from 'vue'
import { type Failure, inLevel, post } from './api'
import { attempt, changed, tell, tellFailure } from './notices'

/** What a change says: the run that `changes/RUN_ID/undo` takes back, when it can be. */
export interface Changed { undo?: string | null }
export type Change = ReturnType<typeof useChanges>['change']

const REST = 400 // ms: the second of two quick presses may come after the first was answered

/** One change at a time: a press while another is made, or right after it, does nothing (`making`
 * says why). It would only find that it is so already, and take the place of the first one's Undo. */
export function useOneAtATime() {
  const making = ref<string | null>(null)
  let rest: number | undefined
  onBeforeUnmount(() => clearTimeout(rest))
  async function alone<T>(work: () => Promise<T>): Promise<T | undefined> {
    if (making.value) return undefined
    making.value = 'A change of it is being made'
    try {
      return await work()
    } finally {
      rest = window.setTimeout(() => { making.value = null }, REST)
    }
  }
  return { alone, making }
}

/** What a form says of a change of it that was `refused`: beside its fields while it is on the
 * page. Once it was left, a notice says it, and `what` did not come of it. */
export function useRefused() {
  const refused = shallowRef<Failure | null>(null)
  let left = false
  onBeforeUnmount(() => { left = true })
  function refuse(failure: Failure, what: string): void {
    if (left) tellFailure({ code: failure.code, message: `${what}: ${failure.message}`, hint: failure.hint })
    else refused.value = failure
  }
  return { refused, refuse }
}

/** Changes made in `level`, after each of which `then` shows what there is now. */
export function useChanges(level: () => string, then: () => Promise<unknown>) {
  const { alone, making } = useOneAtATime()

  /** Do one: true when it was done. `what` says what was done, and by which operation. */
  const change = async (path: string[], body: object, what: string): Promise<boolean> =>
    await alone(() => make(path, body, what)) ?? false
  async function make(path: string[], body: object, what: string): Promise<boolean> {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    let run: string | null | undefined
    const done = await attempt(async () => {
      const answer = await post<Changed>(inLevel(there, ...path), body)
      run = answer.undo
      return answer
    })
    if (done && run) {
      const id = run
      // what there is now shows also when it was not undone: something else changed it since
      changed(what, () => post(inLevel(there, 'changes', id, 'undo')).finally(then))
    } else if (done) tell('Nothing changed: it was so already.')
    await then()
    return done
  }
  return { change, making }
}
