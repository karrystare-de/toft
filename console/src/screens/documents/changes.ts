// The changes a page makes of documents and of library files: each a run of its own, one at a time,
// with a notice. What takes one back is another operation of `docs` (`docs.restore` after
// `docs.delete`), which keeps nothing of what it replaces: so it is done only while the document is
// as the change left it (`stillSo`).
import { type Failure, get, inLevel, post } from '../../api'
import { useInTurn, useOneAtATime } from '../../changes'
import { attempt, changed, tell } from '../../notices'
import { changedSince, type Undo } from '../../undos'
import { flushed } from './keeper'

/** An operation of `docs` on one of them, by the end of its address, and what it is given. */
export type Step = [what: string, given?: object]
type Told = {
  text: string
  /** Whether it changed nothing. */
  same?: boolean
} & (
  /** What takes it back, when something does, and what of the document it left so. */
  | { back: Step; left: Left } | { back?: never; left?: never })
/** Some of what a document's own answer says of it. */
type Left = Record<string, unknown>
/** A document as it was made: nobody has written in it. */
export const NEW: Left = { status: 'active', latest: 1, draft: false }

const same = (now: unknown, left: unknown): boolean => (left && typeof left === 'object'
  ? Object.entries(left).every(([name, value]) => same((now as Left | null)?.[name], value))
  : (now ?? '') === (left ?? ''))
const NAMED: Record<string, string> = { latest: 'text', draft: 'text', edit: 'text' }
/** Refuse to take a change of the document back once something later changed the same. */
export async function stillSo(level: string, of: 'documents' | 'library', id: string, left: Left): Promise<void> {
  const now = await get<Left>(inLevel(level, of, id))
  const changed = Object.keys(left).find((name) => !same(now[name], left[name]))
  if (changed) throw changedSince(`its ${NAMED[changed] ?? changed} was changed again`)
}
/** What takes back that a document was made: it goes to the trash, unless somebody wrote in it. */
export const unmake = (level: string, id: string): Undo => ({
  level,
  back: async () => {
    await flushed(level, id)
    await stillSo(level, 'documents', id, NEW)
    await post(inLevel(level, 'documents', id, 'delete'))
  },
})
interface How {
  /** Done before it: have what was typed kept, say. */
  first?: () => Promise<unknown>
  /** Whether it can give the document another text, and so can its Undo. */
  rewrites?: boolean
  /** Shows why it was not done, in place of a notice. */
  refused?: (failure: Failure) => void
}
type Within = <T>(make: () => Promise<T>) => Promise<T>

/** `then` shows what there is after each change; `rewriting` has those in it that rewrite. `of`:
 * library files, in place of documents. */
export function useDocumentChanges(level: () => string, then: () => Promise<unknown>, rewriting: Within = (make) => make(), of: 'documents' | 'library' = 'documents') {
  const { alone, making } = useOneAtATime()
  const queued = useInTurn()
  /** Do one of `id`, after the one that is being made; `said` tells what was done, from its answer.
   * True when it was done. */
  function inTurn<T>(id: string, [what, given]: Step, said: (answer: T) => Told, { first, rewrites, refused }: How = {}): Promise<boolean> {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    const one = ([path, body]: Step) => post<T>(inLevel(there, of, id, path), body)
    const within: Within = rewrites ? rewriting : (make) => make()
    return queued(() => within(async () => {
      let answer: T | undefined
      const done = await attempt(async () => {
        await first?.()
        return (answer = await one([what, given]))
      }, refused)
      if (done) {
        const { text, back, left, same } = said(answer as T)
        const undo = async () => {
          await stillSo(there, of, id, left ?? {})
          return await one(back as Step)
        }
        if (same) tell(text)
        else changed(text, back && { level: there, back: () => within(() => undo().finally(then)) })
      }
      await then()
      return done
    }))
  }
  /** The same, but a press while one is made is none (`making` says why). */
  const change = async <T>(...asked: Parameters<typeof inTurn<T>>): Promise<boolean> => await alone(() => inTurn<T>(...asked)) ?? false
  return { change, inTurn, making }
}
