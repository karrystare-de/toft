// A call of the server's that was started and that no page waits for: it goes on when the page is
// left, and is asked how it goes.
import { type Failure, failureOf, get } from './api'

const [AGAIN, SLOWER, SLOWEST] = [200, 1.4, 4000] // ms: a small one is done at once, another waits long before it runs
const AFTER_FAILURE = 5000 // ms
const PASSING = new Set(['CONSOLE_STOPPED', 'LEVEL_BUSY'])

/** What `path` says of a started call, asked again until `enough` is known of it. With `told` it is
 * asked again too while the console gives no answer, and that is told each time (null once it
 * does): the call goes on all the same, and how it ended is what counts. */
export async function follow<T>(path: string, enough: (now: T) => unknown, told?: (failure: Failure | null) => void): Promise<T> {
  for (let wait = AGAIN; ; wait = Math.min(wait * SLOWER, SLOWEST)) {
    try {
      const now = await get<T>(path)
      told?.(null)
      if (enough(now)) return now
    } catch (error) {
      const failure = failureOf(error)
      if (!told || !PASSING.has(failure.code)) throw error
      told(failure)
      wait = AFTER_FAILURE
    }
    await new Promise((later) => setTimeout(later, wait))
  }
}
