// The initiatives a level has, for the library's filter and for a new design. Which ones a design
// belongs to is asked for with the design (`Line.initiatives`), or by its page (`InitiativeField`).
import { shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { nameOf } from '../initiatives/initiatives'

export interface Offered { id: string; name: string; status: string; level: string }

/** Those that are not put away, the ones that go on first; null until they are known. */
export function useInitiatives(level: () => string, every: () => number | null) {
  const offered = shallowRef<Offered[] | null>(null)
  usePoll<{ initiatives: Offered[] }>({
    ask: (signal) => get(inLevel(level(), 'initiatives', 'names'), {}, signal),
    got: (answer) => { offered.value = answer.initiatives },
    every,
  })
  return offered
}
/** Two may have one name: one of a tenant and one of personal's. */
export const saidOf = (one: Offered, inTenant: boolean): string =>
  [nameOf(one), inTenant && one.level === 'personal' && 'Personal', one.status !== 'active' && one.status].filter(Boolean).join(' · ')
