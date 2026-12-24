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
}
export interface State { server: Server | null }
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
