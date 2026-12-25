// Which pipelines use a lake table or a saved query: for the page of that one, and for the question
// before it goes. Those that toft can't read are told too, as each of them may.
import { shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'

/** The steps of a pipeline that read a table (that run a query), those that write it, and those that
 * write another one `through` whose contract it is needed. */
export interface UsedBy { id: string; name: string; reads: string[]; writes: string[]; through: { table: string; steps: string[] }[] }
export interface Uses {
  pipelines: UsedBy[]
  may: { id: string; name: string }[]
  /** The tables whose contract looks at it, or can't be read; null when nobody can tell here. */
  contracts: { table: string; readable: boolean }[] | null
  /** The same in sentences, a few names at most; none when no pipeline uses it. */
  said: string[]
}
/** What is asked about: one of the two. */
export type Used = { table: string } | { query: string }

export const askUses = (level: string, of: Used, signal?: AbortSignal) => get<Uses>(inLevel(level, 'pipelines', 'uses'), of, signal)

/** The pipelines that use what `of` names, asked for once and when the page is shown again; null
 * until that is known. */
export function useUses(level: string, of: Used) {
  const uses = shallowRef<Uses | null>(null)
  const { failure } = usePoll<Uses>({
    ask: (signal) => askUses(level, of, signal),
    got: (answer) => { uses.value = answer },
    every: () => null,
    whenShown: true,
  })
  return { uses, failure }
}
