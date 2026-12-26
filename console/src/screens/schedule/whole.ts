// One entry as it is now. A day of a series is named by its date there and the time the series has
// (`2026-12-24T14:30`), so an address, a draft and an open form name it by a time that may be over.
import { failureOf, get, inLevel } from '../../api'
import type { Whole } from './shapes'

/** Whether two names are of one day of a series, whatever time it had. */
export const isSameDay = (one: string, other: string): boolean => one.slice(0, 10) === other.slice(0, 10)

/** The entry, and the day `on` of it: also when its series got another time since. A date that the
 * series has no more is refused, as every day that it never had. */
export async function askWhole(level: string, id: string, on: string | null, signal: AbortSignal): Promise<Whole> {
  const at = (day: string | null) => get<Whole>(inLevel(level, 'schedule', id), { on: day }, signal)
  try {
    return await at(on)
  } catch (error) {
    if (!on || failureOf(error).code !== 'NOT_ON_THAT_DAY') throw error
    const { next } = await at(null)
    const now = next && on.slice(0, 10) + next.on.slice(10)
    if (!now || now === on) throw error
    return at(now)
  }
}
