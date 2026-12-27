// What the server says of lakes and their tables (src/toft/console/screens/lakes.py).
import type { Issue } from '../../api'
import type { GridCell } from '../../components/DataGrid.vue'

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
  /** Its folder isn't there, and so none of its tables. */
  problem: Issue | null
}
/** `more`: tables that the answer had no room for. */
export interface Lakes { lakes: Lake[]; more: number }

/** What is told of a table's contract: `checked_as` is what a check of it, at the table's version,
 * keeps in run history; `tested`, that the write which made the version tested its rows by it, and
 * `broken` the warn rules that they broke (`trust.ts` reads it). What a test says holds for a while
 * only when a rule asks for rows no older than `fresh_for_s`, or looks into `others`' rows. */
export interface Promised {
  count?: number
  id?: string
  checked_as?: string
  tested?: boolean
  broken?: string | null
  fresh_for_s?: number | null
  others?: string[]
  unreadable?: boolean
}
/** A table's newest version, and who made it: `outside` when no run of toft's did. `version_id` is
 * no other version's, though its number may come again. */
export interface Written {
  version: number
  version_id: string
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
  /** Its own whatever its lake's alias is: run history keeps it. */
  table_id: string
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
  /** None while it runs, and for one that was interrupted. */
  finished_at: string | null
  opened_by: string | null
  parent_operation: string | null
}
/** `broken`: the rules that did not hold, as run history keeps them. */
export interface Check extends Ran { broken: string | null }
/** A write that the contract `contract_id` refused is told from one that failed another way. `mode`:
 * `append`, `merge` or `overwrite`; null for one that ended before that was kept. */
export interface Write extends Check { refused: boolean; contract_id: string | null; mode: string | null }
/** The last write of each table that was meant, by the table's id, or `named` by the name it was
 * asked with when it kept no id; and the last check of each contract at a version. */
export interface Last { writes: Record<string, Write>; named: Record<string, Write>; checks: Record<string, Check> }

export interface Column { name: string; type: string }
export interface Rule {
  place: number
  type: string
  name: string | null
  level: string
  /** What must hold, in words. */
  holds: string
  /** The other table that it looks into. */
  to: string | null
}
/** What finds the rows that break one of them: its SQL, the version of the table it reads, and the
 * other tables it reads, as they are when it runs. */
export interface RuleQuery { sql: string; version: number; others: string[] }
export interface Table extends Written {
  table: string
  table_id: string
  /** The table's own, which stays with another alias, in the trash and back; one made anew has another. */
  delta_id: string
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
  /** The lakes of its level that no statement reads, by alias: it may be in one, or a rule look into one. */
  archived_lakes: string[]
}
/** It is as it was, by its mark: but for the lakes, which it has no part in. */
export type SameTable = { same: true } & Pick<Table, 'archived_lakes'>
/** What made a version's run: the run it is a part of and what that was about, or where it was started. */
export interface Maker { opened_by: string | null; notebook: string | null; parent_operation: string | null; parent_about: string | null }
/** `maker`: null when the level's history has no such run. */
export interface Version { version: number; at: string | null; operation: string | null; rows: number | null; run_id: string | null; maker: Maker | null; readable: boolean | null }
export interface Versions { versions: Version[]; more: boolean }
export interface Link { id: string; type: string; kind: string | null; name: string; status: string; link: string; out: boolean }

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
  sample: { columns: string[]; rows: GridCell[][] }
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
  /** Which version a summary read, and which contract at which version a check was of. */
  version_id: string | null
  checked_as: string | null
  columns: Summary[] | null
  verdicts: Verdict[] | null
}
