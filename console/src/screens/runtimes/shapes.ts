// What the console says of runtimes (src/toft/console/screens/runtimes.py).
import type { Finding } from '../storage/shapes'

/** The pipeline that a runtime was made for: it is `gone` when its name is all that is left. */
export interface Owner { name: string; state: 'open' | 'archived' | 'draft' | 'gone' }
interface About {
  name: string
  /** `runtimes/NAME`: by it the sizes are given. */
  scope: string
  status: string
  made_by: 'manual' | 'auto' | 'pipeline'
  owner: Owner | null
  features: string[]
  built_at: string | null
  expires_at: string | null
  created_at: string
  last_used_at: string | null
  last_error_code: string | null
  /** The one that calls install into: it is never removed. */
  is_default: boolean
  findings: Finding[]
}
export interface Line extends About { packages: string[] }
export interface Listed {
  /** How many bytes the doctor finds too many for the package store. */
  store_large_at: number
  runtimes: Line[]
}
export interface Runtime extends About {
  /** Added by hand, and whether its lock pins each. */
  packages: { package: string; lock: string }[]
  /** Its runtime.toml; null when that can't be read. */
  definition: string | null
  installed: { name: string; version: string }[]
  recent_runs: { run_id: string; operation: string; status: string; started: string }[]
  built?: boolean
  expires_after_days?: number | null
  python?: string | null
  source?: string | null
  stale?: string[]
}
/** `bytes` is null until it is counted, and when it can't be. */
export interface Size { bytes: number | null; sized_at: string | null; size_problem: string | null }
export interface Sizes {
  runtimes: Record<string, Size>
  /** Null when the level has no package store yet. */
  store: (Size & { scope: string }) | null
  /** How many are still counted. */
  left: number
}
