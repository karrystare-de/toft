// The changes an artifact's page makes: each a run of its own, with a notice whose Undo takes back
// that change alone (`artifacts.undo`).
import { inLevel, post } from '../../api'
import { attempt, changed, tell } from '../../notices'
import type { Changed } from './shapes'

/** Changes made in `level`, after each of which `then` shows what there is now. */
export function useChanges(level: () => string, then: () => Promise<unknown>) {
  /** Do one: true when it was done. `what` says what was done, and by which operation. */
  return async function change(path: string[], body: object, what: string): Promise<boolean> {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    let run: string | null | undefined
    const done = await attempt(async () => {
      run = (await post<Changed>(inLevel(there, ...path), body)).undo
    })
    if (done && run) {
      const id = run
      changed(what, async () => {
        await post(inLevel(there, 'changes', id, 'undo'))
        await then()
      })
    } else if (done) tell('Nothing changed: it was so already.')
    await then()
    return done
  }
}
