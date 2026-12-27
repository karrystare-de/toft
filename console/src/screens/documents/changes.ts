// The changes a page makes of documents and of library files: each a run of its own, one at a time,
// with a notice and its Undo.
import { type Failure, inLevel, post } from '../../api'
import { butFor, useInTurn, useOneAtATime } from '../../changes'
import { attempt, changed, tell } from '../../notices'
import { takenBack, type Told, type Undo } from '../../undos'
import { flushed } from './keeper'

/** An operation of `docs` on one of them, by the end of its address, and what it is given. */
export type Step = [what: string, given?: object]
interface Said {
  text: string
  /** Whether it changed nothing. */
  same?: boolean
}
/** What takes back that a document was made (`id`), once what was typed in it is kept: it goes to the
 * trash, unless somebody wrote in it. */
export const unmake = (made: Told, level: string, id: string, then?: () => unknown): Undo => takenBack(made, then, async (undo) => {
  await flushed(level, id)
  return await undo()
})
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
  function inTurn<T>(id: string, [what, given]: Step, said: (answer: T) => Said, { first, rewrites, refused, known = [] }: How = {}): Promise<boolean> {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    const within: Within = rewrites ? rewriting : (make) => make()
    return queued(() => within(async () => {
      let answer: (T & Told) | undefined
      const done = await attempt(async () => {
        await first?.()
        return butFor(known, answer = await post<T & Told>(inLevel(there, of, id, what), given))
      }, refused)
      if (done && answer) {
        const { text, same } = said(answer)
        if (same) tell(text)
        else changed(text, takenBack(answer, undefined, (undo) => within(() => undo().finally(then))))
      }
      const looked = then()
      // one that was refused at its field changed nothing: its reader may go on while the page looks again
      if (done || !refused) await looked
      return done
    }))
  }
  /** The same, but a press while one is made is none (`making` says why). */
  const change = async <T>(...asked: Parameters<typeof inTurn<T>>): Promise<boolean> =>
    await alone(() => inTurn<T>(...asked), (done) => done || !asked[3]?.refused) ?? false
  return { change, inTurn, making }
}
