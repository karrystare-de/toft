// What the server says of a level's notebooks, as `screens/notebooks.py` answers it.
import type { Session } from '../runs/shapes'

/** A running JupyterLab. Its address is JupyterLab's own, which asks for its token: the page shows
 * it through the console's (`frames.ts`). */
export interface Server {
  pid: number
  port: number
  url: string
  folder: string
  since: string
  /** Off for one that runs and gives no answer now: a busy computer, or one that wakes up. */
  answers: boolean
}
export interface State {
  server: Server | null
  /** Somebody stopped it since the console began: it is started when the reader says so. */
  stopped: boolean
  /** When the console began: JupyterLab's page of one before it is at an address that is gone. */
  console: string
}
export interface Job {
  run_id: string
  operation: string
  about: string | null
  status: string
  started_at: string
  finished_at: string | null
}
export interface Beside {
  /** Of the notebook in front; null when it has none, or none is in front. */
  session: Session | null
  jobs: Job[]
  more: boolean
  others: Session[]
  more_others: number
}
