// What a list shows of each table. It is asked a part at a time, as one part may be enough work for
// the server; and with the mark of what is known already, so a table that is as it was costs
// nothing. The page keeps it by level: a reader who comes back has it at once.
import { ref, type ShallowRef, shallowRef } from 'vue'
import { get, inLevel, post } from '../../api'
import { usePoll } from '../../poll'
import type { Fact, Facts, Last, Told } from './shapes'

const PART = 200 // tables asked about at once
const EVERY = 15_000

const known = new Map<string, ShallowRef<ReadonlyMap<string, Fact>>>()
function knownIn(level: string): ShallowRef<ReadonlyMap<string, Fact>> {
  const had = known.get(level) ?? shallowRef(new Map())
  known.set(level, had)
  return had
}
/** For a test: a page that starts anew knows nothing. */
export const forgetFacts = (): void => known.clear()

const NOTHING = {
  version: 0, at: null, operation: null, run_id: null, outside: false, rows: null, files: 0, bytes: 0, columns: [], more_columns: 0, note: null, contract: {},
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

/** The last write of each table and the last check of each contract. */
export function useLast(level: () => string, every: () => number = () => EVERY) {
  const last = shallowRef<Last | null>(null)
  const { now } = usePoll<Last>({
    ask: (signal) => get(inLevel(level(), 'lakes', 'last'), {}, signal),
    got: (answer) => { last.value = answer },
    every,
    whenShown: true,
  })
  return { last, now }
}
