// What the server says of runs and sessions, as `screens/runs.py` answers it.
import type { Issue } from '../../api'
import type { DayOfWord } from '../../components/DayWords.vue'

export interface RunLine {
  run_id: string
  operation: string
  about: string | null
  status: string
  duration: string | null
  runs_in: string | null // null: its runtime's name is not known yet, or it reached none
}
export interface RunRow extends RunLine {
  parent: string | null
  parent_operation: string | null
  environment: string | null
  opened_by: string | null
  notebook: string | null
  started_at: string
  /** The first error of one that failed, or was done in part: its code, and its first sentence. */
  error_code: string | null
  error: string | null
}
export interface RunPage {
  runs: RunRow[]
  more: boolean
  warnings?: Issue[]
}
/** A param to give again, why, and what is left of it. */
export interface ToGive { field: string; why: string; kept: unknown }
/** An artifact by its id; its status is `missing`, and the rest null, once it is gone. */
export interface NamedArtifact {
  id: string
  type: string | null
  name: string | null
  status: string
  kind: string | null
  read_only: boolean | null
}
export interface Run extends RunLine {
  module: string
  caller: string | null
  parent_run_id: string | null
  /** The run whose call it made again. */
  rerun_of: string | null
  /** Why the console never makes its call again, and what to type instead. */
  no_rerun: string | null
  /** What it changed can be taken back now: once, for an hour. */
  undo: boolean
  /** What history did not keep whole of its params: a re-run asks for it, and a preset each time. */
  asks_for: ToGive[]
  /** Which day each date word of its params was. */
  dates: DayOfWord[]
  tenant: string | null
  level: string
  environment: string | null
  session_id: string | null
  opened_by: string | null
  notebook: string | null
  job: boolean // running in a runtime
  can_cancel: boolean // such a job, or a call of the console's that waits for a program
  started_at: string
  finished_at: string | null
  params: Record<string, unknown> | null
  /** How far a running job got, when it says so itself: a pipeline's steps. */
  progress?: Record<string, unknown>
  /** How long such a run usually takes (`8m02s`), of one that runs, once that can be said. */
  usually_takes?: string
  result: { report?: Record<string, unknown>; errors?: Issue[]; warnings?: Issue[] } | null
  children: RunLine[]
  artifacts: NamedArtifact[]
  warnings: Issue[]
}
/** A preset, as `runs.presets` lists it. Without an operation, its save has not finished. */
export interface PresetLine {
  name: string // `personal:NAME` for one of personal's, seen from a tenant
  operation: string | null
  about: string | null
  description: string | null
  tags: string[]
  /** What it asks for each time; null for one that can't run now. */
  asks_for: string[] | null
  /** The params whose value the operation takes no longer, with that value. */
  wrong: Record<string, unknown>
  /** Its last run at this level: none of personal's, seen from a tenant. */
  last_status: string | null
  last_run_at: string | null
  last_run: string | null
  saved_at: string | null
  id: string
}
export interface Preset extends Pick<PresetLine, 'name' | 'operation' | 'description' | 'tags' | 'saved_at' | 'id'> {
  params: Record<string, unknown>
  asks_for?: ToGive[] // none for one that can't run now
}
export interface Saved {
  name: string
  id: string
  operation: string
  asks_for: string[]
  /** It took the place of the call that its name had. */
  replaced?: boolean
}
/** A run's call as a command: `lacks` are the params to fill in, `folder` that it works only in
 * the folder the console was started in. */
export interface Command { command: string; lacks: string[]; folder: boolean }
/** A part of a run's log: without `start`, all there is of it. */
export interface Log {
  log: string | null
  start?: number
  end?: number
  size?: number
  live: boolean
  note?: string
  kept_in?: string
  /** Where what is still held of a live log begins, when its start is let go. */
  first?: number
}
export interface Session {
  token: string
  tenant: string
  environment: string | null
  notebook: string | null
  opened_at: string | null
  last_call_at: string | null
  expires_at: string | null
  opened_by: string | null
  expired: boolean
  current: boolean
  jobs: { run_id: string; operation: string }[]
}
