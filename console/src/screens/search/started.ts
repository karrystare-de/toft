// A call that was started, followed by a page that does not wait for it.
import { get, inLevel } from '../../api'
import type { Started } from './form'

const [AGAIN, SLOWER, SLOWEST] = [300, 1.3, 5000] // ms: a call may wait long before it runs

/** How a started call goes, asked again until `enough` is known of it. It goes on when the reader
 * leaves the page. */
export async function follow(level: string, startedId: string, enough: (now: Started) => unknown): Promise<Started> {
  for (let wait = AGAIN; ; wait = Math.min(wait * SLOWER, SLOWEST)) {
    const now = await get<Started>(inLevel(level, 'started', startedId))
    if (enough(now)) return now
    await new Promise((later) => setTimeout(later, wait))
  }
}
