// The changes an artifact's page makes: each a run of its own, with a notice whose Undo takes back
// that change alone (`artifacts.undo`).
import { onBeforeUnmount, ref } from 'vue'
import { inLevel, post } from '../../api'
import { attempt, changed, tell } from '../../notices'
import type { Changed } from './shapes'

const REST = 400 // ms: the second of two quick presses may come after the first was answered
export type Change = ReturnType<typeof useChanges>['change']

/** Changes made in `level`, after each of which `then` shows what there is now. One at a time: a
 * press while another is made, or right after it, does nothing (`making` says why). It would only
 * find that it is so already, and take the place of the first one's Undo. */
export function useChanges(level: () => string, then: () => Promise<unknown>) {
  const making = ref<string | null>(null)
  let rest: number | undefined
  onBeforeUnmount(() => clearTimeout(rest))

  /** Do one: true when it was done. `what` says what was done, and by which operation. */
  async function change(path: string[], body: object, what: string): Promise<boolean> {
    if (making.value) return false
    making.value = 'A change of it is being made'
    try {
      return await make(path, body, what)
    } finally {
      rest = window.setTimeout(() => { making.value = null }, REST)
    }
  }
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
