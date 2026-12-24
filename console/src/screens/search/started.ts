// A call that was started, followed by a page that does not wait for it.
import { Failure, get, inLevel, post } from '../../api'
import { humanSize } from '../../size'
import type { Begun, Started } from './form'

const [AGAIN, SLOWER, SLOWEST] = [300, 1.3, 5000] // ms: a call may wait long before it runs

/** `1.0 KiB of 4.0 KiB (25%)`: how much of what it copies is copied. */
export const shareOf = ({ done, total }: NonNullable<Started['progress']>): string =>
  `${humanSize(done)} of ${humanSize(total)} (${Math.floor((100 * done) / total)}%)`

/** How a started call goes, asked again until `enough` is known of it; `see` is told of each answer.
 * It goes on when the reader leaves the page. */
export async function follow(level: string, startedId: string, enough: (now: Started) => unknown, see?: (now: Started) => void): Promise<Started> {
  for (let wait = AGAIN; ; wait = Math.min(wait * SLOWER, SLOWEST)) {
    const now = await get<Started>(inLevel(level, 'started', startedId))
    see?.(now)
    if (enough(now)) return now
    await new Promise((later) => setTimeout(later, wait))
  }
}

const over = ({ ended }: Started) => ended
/** Make a call that needs no form, wait until it has ended, and give its answer; throws why when it
 * was not done. What it asks first is taken as said: the press that makes it was the answer. */
export async function make(level: string, operation: string, params: Record<string, unknown>): Promise<Started> {
  const at = inLevel(level, 'commands', operation, 'start')
  const begin = (confirmed?: string[]) => post<Begun>(at, { params, once: crypto.randomUUID(), confirmed })
  let begun = await begin()
  for (let asked = 0; begun.asks.length && asked < 2; asked += 1) begun = await begin(begun.asks) // twice, of tier S2
  const [problem] = begun.problems
  if (problem) throw new Failure({ code: 'INVALID_PARAMS', message: `${problem.field}: ${problem.message}`, hint: problem.hint })
  const now = await follow(level, begun.started ?? '', over)
  const [error] = now.errors ?? []
  if (error) throw new Failure(error)
  return now
}
