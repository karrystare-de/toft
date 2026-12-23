// The changes a page makes of documents: each a run of its own, one at a time, with a notice. What
// takes one back is another operation of `docs` (`docs.restore` after `docs.delete`).
import { inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import { attempt, changed, type Notice, tell } from '../../notices'

/** An operation of `docs` on one document, by the end of its address, and what it is given. */
export type Step = [what: string, given?: object]
interface Told<T> {
  text: string
  /** What takes it back, when something does; or why it changed nothing. */
  back?: Step
  same?: boolean
  hint?: string
  act?: Notice['act']
  answer?: T
}

export function useDocumentChanges(level: () => string, then: () => Promise<unknown>) {
  const { alone, making } = useOneAtATime()
  /** Do one of the document `id`, `first` having what was typed kept; `said` tells what was done,
   * from its answer. True when it was done. */
  const change = async <T>(
    id: string, [what, given]: Step, said: (answer: T) => Told<T>, first?: () => Promise<unknown>,
  ): Promise<boolean> => await alone(async () => {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    const one = ([path, body]: Step) => post<T>(inLevel(there, 'documents', id, path), body)
    let answer: T | undefined
    const done = await attempt(async () => {
      await first?.()
      return (answer = await one([what, given]))
    })
    if (done) {
      const { text, back, same, hint, act } = said(answer as T)
      if (same || (hint && !back)) tell(text, { hint, act })
      else changed(text, back && (() => one(back).finally(then)), act)
    }
    await then()
    return done
  }) ?? false
  return { change, making }
}
