// What the server says of lakes and their tables (src/toft/console/screens/lakes.py).
import type { Issue } from '../../api'

export interface Listed { table: string; artifact_id: string | null }
export interface Lake {
  /** `personal:ALIAS` for one of personal's, seen from a tenant. */
  alias: string
  scope: string
  personal: boolean
  archived: boolean
  classification: string
  purpose: string | null
  tables: Listed[]
}
/** `more`: tables that the answer had no room for. */
export interface Lakes { lakes: Lake[]; more: number }

/** What is told of a table's contract: `checked_as` is what a check of it, at the table's version,
 * keeps in run history; `tested`, that the write which made the version tested its rows by it. */
export interface Promised {
  count?: number
  id?: string
  checked_as?: string
  tested?: boolean
  unreadable?: boolean
}
/** A table's newest version, and who made it: `outside` when no run of toft's did. */
export interface Written {
  version: number
  at: string | null
  operation: string | null
  run_id: string | null
  outside: boolean
  rows: number | null
  files: number
  bytes: number
}
/** What a list shows of a table; its columns by name, the first of them. */
export interface Fact extends Written {
  table: string
  /** Another once the table, its note or its contract is. */
  mark: string
  columns: string[]
  more_columns: number
  note: string | null
  contract: Promised
  problem: Issue | null
}
export interface Same { table: string; mark: string; same: true }
/** One that can't be told of has only why. */
export type Told = Fact | Same | { table: string; mark: string; problem: Issue }
export interface Facts { tables: Told[]; left: string[] }

export interface Ran {
  run_id: string
  operation: string
  status: string
  started_at: string
  opened_by: string | null
  parent_operation: string | null
}
/** A write that the contract refused is told from one that failed another way. */
export interface Write extends Ran { refused: boolean }
/** The last write of each table that was meant, and the last check of each contract at a version. */
export interface Last { writes: Record<string, Write>; checks: Record<string, Ran> }

export interface Column { name: string; type: string }
export interface Rule {
  place: number
  type: string
  name: string | null
  level: string
  /** What must hold, in words. */
  holds: string
}
export interface Table extends Written {
  table: string
  scope: string
  level: string
  classification: string
  columns: Column[]
  more_columns: number
  artifact_id: string | null
  note: string | null
  /** `text` is its rules as they were given, as JSON. */
  contract: Promised & { rules?: Rule[]; text?: string }
  mark: string
}
export interface Version { version: number; at: string | null; operation: string | null; rows: number | null; run_id: string | null }
export interface Versions { versions: Version[]; more: boolean }
export interface Link { id: string; type: string; name: string; status: string; link: string; out: boolean }

/** A column in a summary: values as text, a long one cut. */
export interface Summary {
  name: string
  type: string
  rows: number
  nulls: number
  distinct: number
  min: string | null
  max: string | null
}
export interface Verdict {
  place: number
  type: string
  name: string | null
  level: string
  passed: boolean
  violations: number | null
  detail: string | null
  sample: { columns: string[]; rows: (string | null)[][] }
}
/** How a job of a table goes, and what it found once it ended. */
export interface Answer {
  operation: string
  ended: boolean
  run_id: string | null
  status?: string
  errors?: Issue[]
  warnings: Issue[]
  version: number | null
  columns: Summary[] | null
  verdicts: Verdict[] | null
}
