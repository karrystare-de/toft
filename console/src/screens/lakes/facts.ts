// What a list shows of each table. It is asked a part at a time, as one part may be enough work for
// the server; and with the mark of what is known already, so a table that is as it was costs
// nothing. The page keeps it by level: a reader who comes back has it at once.
import { ref, type ShallowRef, shallowRef, watch } from 'vue'
import { get, inLevel, post } from '../../api'
import { usePoll } from '../../poll'
import type { Fact, Facts, Last, Told } from './shapes'
import type { Known } from './trust'

const PART = 200 // tables asked about at once
const EVERY = 15_000

const known = new Map<string, ShallowRef<ReadonlyMap<string, Fact>>>()
function knownIn(level: string): ShallowRef<ReadonlyMap<string, Fact>> {
  const had = known.get(level) ?? shallowRef(new Map())
  known.set(level, had)
  return had
}
/** For a test: a page that starts anew knows nothing. */
export const forgetFacts = (): void => {
  known.clear()
  lasts.clear()
}

const NOTHING = {
  table_id: '', version: 0, version_id: '', at: null, operation: null, run_id: null, outside: false, rows: null, files: 0, bytes: 0, columns: [], more_columns: 0, note: null, contract: {},
}
const factOf = (told: Told, before: Fact | undefined): Fact | undefined =>
  ('same' in told ? before : { ...NOTHING, ...told })

/** What is known of the tables `names` names, and how many of them it is still to be asked for. */
export function useFacts(level: string, names: () => readonly string[]) {
  const facts = knownIn(level)
  const left = ref(0)
  const { now } = usePoll({
    ask: async (signal) => {
      let wanted = [...names()]
      const some = new Set(wanted)
      if ([...facts.value.keys()].some((name) => !some.has(name))) {
        facts.value = new Map([...facts.value].filter(([name]) => some.has(name)))
      }
      while (wanted.length) {
        left.value = wanted.filter((name) => !facts.value.has(name)).length
        const part = wanted.slice(0, PART)
        const marks = part.map((name) => facts.value.get(name)?.mark ?? '')
        const told = await post<Facts>(inLevel(level, 'lakes', 'facts'), { tables: part, marks }, { signal })
        if (signal.aborted) return
        const all = new Map(facts.value)
        for (const one of told.tables) {
          const fact = factOf(one, all.get(one.table))
          if (fact) all.set(one.table, fact)
        }
        facts.value = all
        if (!told.tables.length) break // it told of none: the next look asks again
        wanted = [...told.left, ...wanted.slice(PART)]
      }
      left.value = 0
    },
    got: () => undefined,
    every: () => EVERY,
    key: () => names().join('\n'),
  })
  return { facts, left, now }
}

const lasts = new Map<string, { last: Last; at: number }>()
const TOO_OLD = 60_000 // ms: what was said of the last writes says no more than that by then

/** The last write of each table and the last check of each contract. While that is not there, or
 * not any more, it says which: no page may say then that a contract is kept. */
export function useLast(level: string, every: () => number = () => EVERY) {
  const had = () => {
    const one = lasts.get(level)
    return one && Date.now() - one.at < TOO_OLD ? one.last : null
  }
  const last = shallowRef<Known>(had() ?? 'looking')
  const { now, failure } = usePoll<Last>({
    ask: (signal) => get(inLevel(level, 'lakes', 'last'), {}, signal),
    got: (answer) => {
      lasts.set(level, { last: answer, at: Date.now() })
      last.value = answer
    },
    every,
    whenShown: true,
  })
  watch(failure, (why) => { if (why) last.value = had() ?? 'untold' })
  return { last, now }
}
