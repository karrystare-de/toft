// The changes a page makes of documents and of library files: each a run of its own, one at a time,
// with a notice. What takes one back is another operation of `docs` (`docs.restore` after
// `docs.delete`).
import { type Failure, inLevel, post } from '../../api'
import { butFor, useInTurn, useOneAtATime } from '../../changes'
import { attempt, changed, tell } from '../../notices'

/** An operation of `docs` on one of them, by the end of its address, and what it is given. */
export type Step = [what: string, given?: object]
interface Told {
  text: string
  /** What takes it back, when something does. */
  back?: Step
  /** Whether it changed nothing. */
  same?: boolean
}
interface How {
  /** Done before it: have what was typed kept, say. */
  first?: () => Promise<unknown>
  /** Whether it can give the document another text, and so can its Undo. */
  rewrites?: boolean
  /** Shows why it was not done, in place of a notice. */
  refused?: (failure: Failure) => void
  /** Warnings that were shown before it was asked for. */
  known?: readonly string[]
}
type Within = <T>(make: () => Promise<T>) => Promise<T>

/** `then` shows what there is after each change; `rewriting` has those in it that rewrite. `of`:
 * library files, in place of documents. */
export function useDocumentChanges(level: () => string, then: () => Promise<unknown>, rewriting: Within = (make) => make(), of: 'documents' | 'library' = 'documents') {
  const { alone, making } = useOneAtATime()
  const queued = useInTurn()
  /** Do one of `id`, after the one that is being made; `said` tells what was done, from its answer.
   * True when it was done. */
  function inTurn<T>(id: string, [what, given]: Step, said: (answer: T) => Told, { first, rewrites, refused, known = [] }: How = {}): Promise<boolean> {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    const one = ([path, body]: Step) => post<T>(inLevel(there, of, id, path), body)
    const within: Within = rewrites ? rewriting : (make) => make()
    return queued(() => within(async () => {
      let answer: T | undefined
      const done = await attempt(async () => {
        await first?.()
        return butFor(known, answer = await one([what, given]))
      }, refused)
      if (done) {
        const { text, back, same } = said(answer as T)
        if (same) tell(text)
        else changed(text, back && (() => within(() => one(back).finally(then))))
      }
      await then()
      return done
    }))
  }
  /** The same, but a press while one is made is none (`making` says why). */
  const change = async <T>(...asked: Parameters<typeof inTurn<T>>): Promise<boolean> => await alone(() => inTurn<T>(...asked)) ?? false
  return { change, inTurn, making }
}
