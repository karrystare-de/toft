// What the runs of a query are given: a profile, how many rows come at a time, and a value for each
// bind. All but the values are kept with the query (`query.remember`), for the next page of it. A
// value, and that it is null or an empty text, is in this page's memory only, by level and query:
// there when its reader comes back, and gone with a reload.
import { reactive } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../../api'
import { useInTurn } from '../../changes'
import { type BindKind, isGiven, KINDS, type Typed } from './binds'
import { SCRATCH } from './keeper'
import type { Remembered } from './shapes'

export const SIZES = [50, 200, 500] // rows at a time
/** In the place of a profile on the Scratch page: the lakes of its level. No profile's name has an `@`. */
export const LAKES = '@lakes'

export interface Given {
  /** Empty while none was picked. On the Scratch page it may be `LAKES`. */
  profile: string
  size: number
  values: Record<string, Typed>
  /** Why the last change of it is not kept with the query. */
  failure: Failure | null
}
interface One { given: Given; kinds: Record<string, string>; said: string; inTurn: ReturnType<typeof useInTurn> }

const all = new Map<string, One>()
/** Whether it says how a value is typed, and not what the value is. */
const isKind = (kind: string | undefined): kind is BindKind =>
  kind !== 'null' && kind !== 'empty' && KINDS.some(([one]) => one === kind)
const wordsOf = ({ profile, size, kinds }: Remembered) => JSON.stringify([profile, size, Object.entries(kinds).sort()])

function find(level: string, id: string, run: Remembered | null): One {
  const key = `${level} ${id}`
  const found = all.get(key) ?? {
    given: reactive<Given>({
      profile: run?.profile ?? (run && id === SCRATCH ? LAKES : ''), size: SIZES.find((size) => size === run?.size) ?? 200, values: {}, failure: null,
    }),
    kinds: { ...run?.kinds }, said: run ? wordsOf(run) : '', inTurn: useInTurn(),
  }
  all.set(key, found)
  return found
}
/** What the query's runs were given last: by this page, else as `run` has it. */
export const givenOf = (level: string, id: string, run: Remembered | null): Given => find(level, id, run).given
/** The profile that was picked, by hand or by the run before; the first one while none was. One that is not
 * offered any more has no other take its place: it may be of another database. */
export const pickedOf = <T extends { name: string }>(given: Given, profiles: readonly T[]): T | undefined =>
  profiles.find(({ name }) => name === given.profile) ?? (given.profile ? undefined : profiles[0])
/** Have a field for each bind, typed as it was last. */
export function fieldsFor(level: string, id: string, names: string[]): void {
  const { given, kinds } = find(level, id, null)
  for (const name of names) {
    const kind = isKind(kinds[name]) ? kinds[name] : 'text'
    given.values[name] ??= { kind, value: kind === 'yes_no' ? 'true' : '' }
  }
}

/** The binds that a value was typed for. The others may be a name that was half typed as the console read it. */
export const namesGiven = ({ values }: Given): string[] => Object.keys(values).filter((name) => values[name] && isGiven(values[name]))

/** Keep with the query what its runs are given now, but for the values; `binds` are those that its
 * text names now. A date stays one while its bind is out of the text, or not read yet. */
export async function remember(level: string, id: string, binds: string[]): Promise<void> {
  const one = find(level, id, null)
  const { given, kinds } = one
  for (const name of binds) if (isKind(given.values[name]?.kind)) kinds[name] = given.values[name].kind
  const now: Remembered = {
    profile: given.profile === LAKES ? null : given.profile || null, size: given.size,
    kinds: Object.fromEntries(Object.entries(kinds).filter(([name, kind]) => binds.includes(name) || kind !== 'text')),
  }
  await one.inTurn(async () => { // so an older one never comes after a newer one
    if (one.said === wordsOf(now)) return
    try {
      await post(inLevel(level, 'queries', id, 'remember'), now)
      one.said = wordsOf(now)
      given.failure = null
    } catch (error) {
      given.failure = failureOf(error)
    }
  })
}

const showing = new Map<string, number>()
/** A page of it shows. With the last one that is left (what this gives) the values go. */
export function holdValues(level: string, id: string): () => void {
  const key = `${level} ${id}`
  showing.set(key, (showing.get(key) ?? 0) + 1)
  return () => {
    const others = (showing.get(key) ?? 1) - 1
    showing.set(key, others)
    const values = others ? {} : all.get(key)?.given.values ?? {}
    for (const name of Object.keys(values)) Reflect.deleteProperty(values, name)
  }
}

/** For a test: a page that starts anew has none. */
export function forgetGiven(): void {
  all.clear()
  showing.clear()
}
