// A dry run or a promote of the server, from its start to its end. Each runs beside the page, so
// one that takes long holds up nothing, and goes on when the page is left.
import { Failure, failureOf, get, inLevel, post } from '../../api'
import type { Call } from './shapes'

const [AGAIN, SLOWER, SLOWEST] = [200, 1.4, 3000] // ms: a small scan is done at once
const AFTER_FAILURE = 5000 // ms
const PASSING = new Set(['CONSOLE_STOPPED', 'LEVEL_BUSY'])

/** Start one and wait for its end. While the console gives no answer it is asked again, and `told`
 * why: the call goes on all the same, and how it ended is what counts. */
export async function run(level: string, what: 'scan' | 'copy', body: object, told: (failure: Failure | null) => void): Promise<Call> {
  const { started } = await post<{ started: string }>(inLevel(level, 'promote', what), { ...body, once: crypto.randomUUID() })
  for (let wait = AGAIN; ; wait = Math.min(wait * SLOWER, SLOWEST)) {
    try {
      const call = await get<Call>(inLevel(level, 'promote', 'calls', started))
      told(null)
      if (call.ended) return call
    } catch (error) {
      const failure = failureOf(error)
      if (!PASSING.has(failure.code)) throw failure
      told(failure)
      wait = AFTER_FAILURE
    }
    await new Promise((later) => setTimeout(later, wait))
  }
}
