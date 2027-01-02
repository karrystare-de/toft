// Cancelling a run, from its own page or from the page of what it is about.
import { inLevel, post } from '../../api'
import { attempt, awayFrom, changed, namesNothing, type Notice, tell } from '../../notices'
import { statusLabel } from '../../status'
import { takenBack, type Told } from '../../undos'

/** What `runs.cancel` answers. */
interface Cancelled extends Told { operation: string; status: string }

/** Cancel a run, and say how it ended: it may have come to its end first. True when it was asked. */
export async function cancelRun(level: string, runId: string, act?: Notice['act']): Promise<boolean> {
  let now: Cancelled | undefined
  const done = await attempt(async () => (now = await post<Cancelled>(inLevel(level, 'runs', runId, 'cancel'))))
  if (now?.status === 'cancelled') changed(`Cancelled ${now.operation}.`, takenBack(level, now), { act })
  else if (now) tell(`${now.operation} ended before it could be cancelled: it ${now.status === 'running' ? 'is still being recorded' : statusLabel(now.status)}.`, { act, on: awayFrom(level, namesNothing(`${now.operation} ended before it could be cancelled.`)) })
  return done
}
