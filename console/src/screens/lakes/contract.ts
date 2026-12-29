// The one change of a table's contract that no form asks for, Clear; and the
// rules that were typed in the form and not set, in the page's memory.
import { shallowReactive } from 'vue'
import { inLevel, post, sending } from '../../api'
import { askBeforeLosing } from '../../unsaved'
import type { Begun, Started, Values } from '../search/form'
import type { Left } from '../search/left'
import { follow, failureIn } from '../search/started'

/** Clear it as a run of the level, and wait for its end: a write of the table goes first. `replaces`:
 * the id of the contract that was seen, or '' for none: another one is never lost. */
export const clearContract = (level: string, table: string, replaces: string): Promise<Started> => sending(clear(level, table, replaces))
async function clear(level: string, table: string, replaces: string): Promise<Started> {
  const body = { clear: true, replaces, once: crypto.randomUUID() }
  const { started } = await post<Begun>(inLevel(level, 'lakes', 'table', table, 'contract'), body)
  const now = await follow(level, started ?? '', ({ ended }) => ended)
  const failure = failureIn(now)
  if (failure) throw failure
  return now
}

/** What was typed, and the id of the contract that was there when it was begun ('' for none). */
interface Typed { values: Values; was: string }
const typed = shallowReactive(new Map<string, Typed>())
const keyOf = (level: string, table: string) => `${level} ${table}`
export const typedOf = (level: string, table: string): Typed | undefined => typed.get(keyOf(level, table))
/** Where the form of a table's contract keeps what is typed in it; `was`: the contract's id now. */
export function keepTyped(level: string, table: string, was: string): Left {
  const key = keyOf(level, table)
  return {
    at: JSON.stringify([level, 'contract', table]),
    now: () => typed.get(key)?.values ?? {},
    keep: (values) => { typed.set(key, { values, was: typed.get(key)?.was ?? was }) },
    drop: () => { typed.delete(key) },
  }
}
askBeforeLosing(() => typed.size > 0)
/** For a test: a page that starts anew has none. */
export const forgetTyped = (): void => typed.clear()
