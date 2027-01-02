// A call that was started, followed by a page that does not wait for it.
import { Failure, failureOf, get, inLevel, post, sayLast } from '../../api'
import type { Came } from '../../forms'
import { type Call, atOnce, claim, news, saw, turn } from '../../following'
import { humanSize } from '../../size'
import { statusLabel, wentWell } from '../../status'
import type { Begun, Started } from './form'

const PASSING = new Set(['CONSOLE_STOPPED', 'NOT_THE_CONSOLE', 'NO_TOKEN', 'LEVEL_BUSY'])
const AGAIN = 5000 // ms after one of these

/** What came of a call that was started from a dialog, and what is done once its form closed for it. */
export interface Goes { came: Came; after?: () => unknown }

/** `1.0 KiB of 4.0 KiB (25%)`: how much of what it copies is copied. */
export const shareOf = ({ done, total }: NonNullable<Started['progress']>): string =>
  `${humanSize(done)} of ${humanSize(total)} (${Math.floor((100 * done) / total)}%)`

/** The calls of forms whose answer has not come, by their address. When the browser's page goes,
 * nobody else knows them: the console need not keep what they will say. */
export const awaited = new Set<string>()
window.addEventListener('pagehide', () => { for (const call of awaited) sayLast(`${call}/left`, {}) })

/** How a call goes that runs, as the one question about all of them says it. */
export const runs = ({ operation, run_id, progress, can_cancel }: Call): Started => ({ operation, ended: false, run_id, progress, can_cancel, warnings: [] })
interface How<T> {
  see?: (now: T) => void
  told?: (failure: Failure | null) => void
  /** What of the news of a running call is enough to go on with, without asking for its answer. */
  runs?: (call: Call) => T
  /** Whoever started the call says how it ended, so this does not keep the notice from it. */
  aside?: boolean
}
/** How a started call goes, until `enough` is known of it; `see` is told of all that is new. It goes
 * on when the reader leaves the page, and says how the call ended in place of the notice of
 * `following.ts`. */
export const follow = (level: string, startedId: string, enough: (now: Started) => unknown, see?: (now: Started) => void, aside = false): Promise<Started> =>
  followAt(inLevel(level, 'started', startedId), startedId, enough, { see, runs, aside })
/** The same, of a call that answers at `path`. With `told`, it is asked again too while the console
 * gives no answer, and that is told each time (null once it does). */
export async function followAt<T extends { ended: boolean }>(path: string, id: string, enough: (now: T) => unknown, { see, told, runs: said, aside }: How<T> = {}): Promise<T> {
  const give = aside ? () => {} : claim(id)
  try {
    await atOnce()
    for (;;) {
      try {
        const now = await get<T>(path)
        told?.(null)
        see?.(now)
        if (now.ended && !aside) saw(id)
        if (enough(now)) return now
      } catch (error) {
        const failure = failureOf(error)
        // the call was started: only what comes of it is not known here
        if (!told || !PASSING.has(failure.code)) throw new Failure({ ...failure, message: failure.message, unsure: true })
        told(failure)
        await new Promise((later) => setTimeout(later, AGAIN))
        await turn()
        continue
      }
      for (let call = await news(id); said && call?.status === 'running'; call = await news(id)) {
        const now = said(call)
        see?.(now)
        if (enough(now)) return now
      }
      await atOnce(true)
    }
  } finally {
    give()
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
  if (problem) throw new Failure({ code: 'INVALID_PARAMS', message: `${problem.field}: ${problem.message}`, hint: problem.hint, level })
  const now = await follow(level, begun.started ?? '', over)
  const failure = failureIn(now)
  if (failure) throw failure
  return now
}
