// What the server says of runs and sessions, as `screens/runs.py` answers it.
import type { Issue } from '../../api'

export interface RunLine {
  run_id: string
  operation: string
  status: string
  duration: string | null
}
export interface RunRow extends RunLine {
  parent: string | null
  parent_operation: string | null
  about: string | null
  runs_in: string
  environment: string | null
  opened_by: string | null
  notebook: string | null
  started_at: string
}
export interface NamedArtifact {
  id: string
  type: string | null
  name: string | null
  read_only: boolean
}
export interface Run extends RunLine {
  caller: string | null
  parent_run_id: string | null
  environment: string | null
  runs_in: string
  session_id: string | null
  opened_by: string | null
  notebook: string | null
  job: boolean // running in a runtime, so it can be cancelled from here
  started_at: string
  finished_at: string | null
  params: Record<string, unknown> | null
  result: { report?: Record<string, unknown>; errors?: Issue[]; warnings?: Issue[] } | null
  children: RunLine[]
  artifacts: NamedArtifact[]
  warnings: Issue[]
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
