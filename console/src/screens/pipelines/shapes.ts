// What the server says of pipelines, as `screens/pipelines.py` answers it.
import type { Issue } from '../../api'
import type { GridCell } from '../../components/DataGrid.vue'

export interface Wrote { step: string; table: string; version: number; rows: number }
/** How the last real run of a pipeline went, from its own run index. */
export interface LastRun {
  run_id: string
  rev: number
  status: string
  started_at: string
  finished_at: string | null
  /** Steps that ended, and the one that failed. */
  done: number
  failed: string | null
  /** Rules of level error that were broken, and in which steps those of level warn were. */
  broken: number
  warned: { step: string; rules: number }[]
  writes: Wrote[]
  error: Issue | null
}
export interface Before { run_id: string; status: string; started_at: string }
/** An input of which nobody can say whether it is newer: `kind` says what `name` is. */
export interface NotKnown {
  kind: string // table, database, address, files, query, lookup, contract, other, step, steps, not_kept
  name: string
  version: number | null
}
/** Whether what a pipeline reads is newer than what its last good run read. */
export interface Inputs {
  /** What is said first: in_personal, never_ran, no_good_run, newer, other_revision, after, not_known or
   * none_newer. */
  state: string
  /** When the run that it was compared with began, and of which revision it was. */
  last_good_at: string | null
  last_good_rev: number | null
  /** The tables with a newer version, and when that was committed. */
  newer: { table: string; at: string | null }[]
  not_known: NotKnown[]
  /** The pipelines that write what it reads, and have to run first. */
  after: string[]
}
export interface Line {
  id: string
  name: string // `personal:NAME` for one of personal's, seen from a tenant
  rev: number
  description: string | null
  saved_at: string
  /** Why its document can't be run by this toft. */
  problem: Issue | null
  steps: number | null
  /** The tables and saved queries it reads, and the tables it writes. */
  reads: string[]
  writes: string[]
  last: LastRun | null
  before: Before[] // the newest first
  inputs: Inputs
}
export interface Listed { pipelines: Line[]; more: number }

export interface Step {
  id: string
  op: string
  inputs: string[]
  sql_sha256: string | null
  /** Those it was given but for its SQL; null for an op this toft lacks. */
  args: { name: string; text: string }[] | null
  /** What it names outside the pipeline. */
  reads: string | null
  writes: string | null
  query: string | null
  /** What it keeps for the steps after it, as they name it: `:ids`, or `big` for a temporary table,
   * which a step may have among its inputs. */
  makes: string | null
}
export interface Variable {
  name: string
  kind: string // scalar, list, bind
  required: boolean
  /** What the document holds, as a person types it. */
  value: string | null
  is_text: boolean
  /** It is a day, or a date word such as `@yesterday`. */
  is_date?: boolean
}
export interface Revision { rev: number; saved_at: string; description: string | null; steps: number | null; problem: Issue | null }
export interface Pipeline {
  id: string
  name: string
  rev: number
  latest: number
  count: number
  description: string | null
  runtime: string | null
  steps: Step[]
  variables: Variable[]
  /** Why this revision can't be run by this toft, or why there is none to load. */
  problem: Issue | null
}
export interface Revisions { count: number; revisions: Revision[] }

/** A rule that rows broke, as a step tells of it: how often, never by which. */
export interface Finding { rule: number; type: string; level: string; violations: number | null }
export interface Went {
  id: string
  op: string
  rows: number | null
  /** How many rows of a source a dry run read, when it left some unread. */
  first_rows: number | null
  seconds: number | null
  findings: Finding[]
  error: { code: string; message?: string } | null
  columns?: { name: string; type: string }[]
}
export interface Run {
  run_id: string
  rev: number | null
  status: string
  started_at: string
  finished_at: string | null
  duration?: string | null
  opened_by: string | null
  notebook: string | null
  /** What each step that ended did, and what was written; null when that is not known here. */
  steps: Went[] | null
  writes: Wrote[] | null
  error: Issue | null
  /** Null when that is not known here: it is older than the dry runs that were asked for. */
  dry_run: boolean | null
  /** It ended before it was known which pipeline it is of: no step began. */
  refused?: boolean
}
export interface Runs { runs: Run[]; more: boolean }

/** Some rows of a report: a cell that is cut is all there is of it. */
export interface Rows { columns: string[]; rows: GridCell[][] }
export interface Verdict {
  step: string
  place: number
  type: string
  name: string | null
  level: string
  passed: boolean
  violations: number | null
  detail: string | null
  sample: Rows
}
/** How a run that this page started goes, and what it did once it ended. */
export interface Answer {
  ended: boolean
  run_id: string | null
  status?: string
  errors?: Issue[]
  warnings: Issue[]
  rev: number | null
  failed: string | null
  /** Null when it tells of none: it goes on, was refused, or its process went away. */
  steps: Went[] | null
  writes: Wrote[] | null
  samples: Record<string, Rows>
  verdicts: Verdict[]
}

/** `was`: the id the step had before, where a step put in front of it gave it another. */
export interface Change { step: string | null; what: string; before: string | null; after: string | null; was: string | null }
export interface Diff { a: number; b: number; changes: Change[] }
