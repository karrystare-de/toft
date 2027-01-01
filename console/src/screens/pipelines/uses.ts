// Which pipelines use a lake table or a saved query, and which saved queries read a table: for the page of
// that one, and for the question before it goes. Those that toft can't read are told too, as each of them may.
import { onBeforeUnmount, ref, shallowRef } from 'vue'
import { failureOf, get, inLevel } from '../../api'
import { usePoll } from '../../poll'

/** The steps of a pipeline that read a table (that run a query), those that write it, and those that
 * write another one `through` whose contract it is needed. */
export interface UsedBy { id: string; name: string; reads: string[]; writes: string[]; through: { table: string; steps: string[] }[] }
export interface Uses {
  pipelines: UsedBy[]
  may: { id: string; name: string }[]
  /** The tables whose contract looks at it, or can't be read; null when nobody can tell here. */
  contracts: { table: string; readable: boolean }[] | null
  /** The saved queries over the lakes that read it, or may, and why that is not sure; null when nobody can tell here. */
  queries: { id: string; name: string; unsure: 'by_value' | 'no_text' | null }[] | null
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

/** A question before `does` is done to a query that a pipeline runs, or may. */
export interface AskedFirst { of: string; does: string; said: string; go: () => unknown }
/** What is about to be archived, of any type. */
interface Going { type: string | null; name: string | null }
const [NAMED, FAILS] = [5, 'Whether a pipeline uses it is not known'] // of many queries, so many are said by their names
/** What is said of the pipelines that run these queries; '' when none does. */
async function saidOf(level: string, queries: readonly string[]): Promise<string> {
  const each = await Promise.all(queries.map(async (query) => {
    const said = await askUses(level, { query }).then(({ said }) => said.join(' '), (error) => `${FAILS}: ${failureOf(error).message}.`)
    return said && queries.length > 1 ? `“${query}”: ${said}` : said
  }))
  const used = each.filter(Boolean)
  const more = used.length - NAMED
  return [...used.slice(0, NAMED), ...(more > 0 ? [`${more} more of these queries are used too.`] : [])].join(' ')
}
/** A pipeline finds a query by its name while that is active: before one is archived or superseded, or some
 * are, its reader hears which run it (`UsedFirst.vue`). Anything else is done at once. */
export function useUnlessUsed(level: () => string) {
  const asking = shallowRef<AskedFirst | null>(null)
  const looking = ref<string | null>(null)
  let here = true
  onBeforeUnmount(() => { here = false })
  async function unlessUsed(of: Going | readonly Going[] | null | undefined, does: string, go: () => unknown): Promise<void> {
    const queries = [of ?? []].flat().flatMap(({ type, name }) => (type === 'query' && name ? [name] : []))
    const [one, ...others] = queries
    if (!one) return void await go()
    if (looking.value) return
    looking.value = 'Looking for the pipelines that use it'
    const said = await saidOf(level(), queries).finally(() => { looking.value = null })
    if (!here) return
    if (said) asking.value = { of: others.length ? `${queries.length} queries` : one, said, does, go }
    else await go()
  }
  return { asking, looking, unlessUsed }
}
