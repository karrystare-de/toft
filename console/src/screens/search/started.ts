// A call that was started, followed by a page that does not wait for it.
import { Failure, failureOf, get, inLevel, post, sayLast } from '../../api'
import { humanSize } from '../../size'
import { statusLabel, wentWell } from '../../status'
import type { Begun, Started } from './form'

const [AGAIN, SLOWER, SLOWEST] = [300, 1.3, 5000] // ms: a call may wait long before it runs

const PASSING = new Set(['CONSOLE_STOPPED', 'LEVEL_BUSY'])

/** `1.0 KiB of 4.0 KiB (25%)`: how much of what it copies is copied. */
export const shareOf = ({ done, total }: NonNullable<Started['progress']>): string =>
  `${humanSize(done)} of ${humanSize(total)} (${Math.floor((100 * done) / total)}%)`

/** The calls of forms whose answer has not come, by their address. When the browser's page goes,
 * nobody else knows them: the console need not keep what they will say. */
export const awaited = new Set<string>()
window.addEventListener('pagehide', () => { for (const call of awaited) sayLast(`${call}/left`, {}) })

/** How a started call goes, asked again until `enough` is known of it; `see` is told of each answer.
 * It goes on when the reader leaves the page. */
export const follow = (level: string, startedId: string, enough: (now: Started) => unknown, see?: (now: Started) => void): Promise<Started> =>
  followAt(inLevel(level, 'started', startedId), enough, { see })
/** The same, of a call that answers at `path`. With `told`, it is asked again too while the console
 * gives no answer, and that is told each time (null once it does). */
export async function followAt<T>(
  path: string, enough: (now: T) => unknown, { see, told }: { see?: (now: T) => void; told?: (failure: Failure | null) => void } = {},
): Promise<T> {
  for (let wait = AGAIN; ; wait = Math.min(wait * SLOWER, SLOWEST)) {
    try {
      const now = await get<T>(path)
      told?.(null)
      see?.(now)
      if (enough(now)) return now
    } catch (error) {
      const failure = failureOf(error)
      if (!told || !PASSING.has(failure.code)) throw error
      told(failure)
      wait = SLOWEST
    }
    await new Promise((later) => setTimeout(later, wait))
  }
}

const over = ({ ended }: Started) => ended
/** Why a call that ended did not do what it was asked for; null when it did. One that was stopped
 * names no error of its own. */
export function failureIn({ operation, errors, status = 'success' }: Started): Failure | null {
  if (errors?.[0]) return new Failure(errors[0])
  if (wentWell(status)) return null
  const hint = 'Its log, on the page of its run, says how far it came. Start it again if it is still needed.'
  return new Failure({ code: 'CALL_STOPPED', message: `${operation} was ${statusLabel(status)} before its end`, hint })
}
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
  const failure = failureIn(now)
  if (failure) throw failure
  return now
}
