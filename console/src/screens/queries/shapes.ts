// What the server says of saved queries and of the rows they give (src/toft/console/screens/
// queries.py and cursors.py).
import type { Issue } from '../../api'
import type { DayOfWord } from '../../components/DayWords.vue'
import type { LakeTable, ProfileTable } from '../../editor/names'

export interface LastRun {
  run_id: string
  operation: string
  status: string
  started_at: string
  opened_by: string | null
  parent_operation: string | null
}
/** What a revision changed in the one before it: nothing is said of the first. */
export interface Change {
  added: number | null
  removed: number | null
  changed: string | null
}
export interface Line extends Change {
  name: string
  id: string
  /** None of a query whose first save has not finished: a warning says what to do. */
  engine: string | null
  rev: number | null
  description: string | null
  tags: string[]
  updated: string | null
  /** Where a search matched its SQL (`**` around it). */
  snippet?: string | null
}
/** The last run of each query that has one, by its id; and since when the history was looked at,
 * when that was not all of it. */
export interface LastRuns {
  last: Record<string, LastRun>
  since: string | null
}
export interface Library {
  queries: Line[]
  found: number
  own: number
  personal: number
  tags: { tag: string; queries: number }[]
  /** What was typed and is not saved: of the queries of this level, archived ones too, and of the
   * new one. */
  drafts: DraftLine[]
}
/** Which text was typed and is not saved. `of`: the id of its query, or `new`. */
export interface DraftLine {
  of: string
  /** The query's; of the new one what was typed for it. None of a query that is gone for good. */
  name: string | null
  /** None of the new one. */
  status: string | null
  engine: string | null
  /** The query's latest revision when the text was begun. */
  after: number | null
  bytes: number | null
  typed_at: string | null
}
/** The draft of a query, or of the new one; with no text (`sql`) when there is none. */
export interface Typed extends DraftLine {
  /** The revision whose text it began as. */
  rev: number | null
  description: string | null
  sql: string | null
  /** Goes up with each change of it: what the next text is said to be made from. */
  edit: number
  run: Remembered | null
}
/** What the query's runs were given, but for the values. */
export interface Remembered {
  profile: string | null
  size: number | null
  /** How the value of each bind was typed, by the bind's name. */
  kinds: Record<string, string>
}
/** What became of a text that was sent: `kept` is false for one that came after a later one.
 * `draft`: whether there is one now; a text that is saved already is none. */
export interface Drafted {
  of: string
  kept: boolean
  draft: boolean
  edit: number
  typed_at: string | null
  /** What of it is not kept, as it holds a password or a token (a warning says so): lines of the SQL,
   * from 1, and the names of texts beside it. The rest is kept. */
  left_out: LeftOut | null
}
export interface LeftOut { lines: number[]; texts: string[] }
export interface Revision extends Change {
  rev: number
  saved_at: string
  bytes: number
}
export interface Query {
  name: string
  id: string
  engine: string
  rev: number
  latest: number
  description: string | null
  tags: string[]
  saved_at: string
  /** None when they can't be read: a warning says why. */
  binds: string[] | null
  sql: string | null
  revisions: Revision[]
  count: number
}
export interface Profile {
  name: string
  environment: string | null
  classification: string
  has_secret: boolean
  production: boolean
}
export interface QueryAnswer {
  query: Query
  links: { id: string; type: string; end_type: string; kind: string | null; name: string; status: string }[]
  profiles: Profile[]
  /** None of personal's in a tenant. */
  typed: Typed | null
}
export interface Diff {
  a: number
  /** None for a text no revision holds. */
  b: number | null
  added: number
  removed: number
  coarse: boolean
  diff: string
  warnings?: Issue[]
}

export interface Column {
  name: string
  type: string
  kind: string
}
/** A value as text; null for none; a long text cut, with how many characters it has. */
export type Cell = string | null | { cut: string; size: number }
export interface Told {
  state: string
  how: string | null
  /** Seconds without a request for rows after which the server closes it. */
  idle_s: number
  error: Issue | null
  run_id: string | null
  /** The lake tables that the statement names, each with the version that was read. */
  read: string | null
  /** Which day each date word of its values is. */
  dates: DayOfWord[]
  batches: number
  rows: number
  batch: { number: number; columns: Column[]; rows: Cell[][] } | null
}
export interface BegunRows {
  problems: { field: string; message: string; hint: string }[]
  asks: string[]
  started: string | null
  /** On the Scratch page, of a profile of production: the yes that the run began with, or the question
   * (`asks`) that waits for one. */
  yes?: Yes | null
  /** On the Scratch page, the profile as the console has it as it answers; none over the lakes. */
  profile?: OnWhat['profiles'][number] | null
}

/** A yes to a profile of production, which the console's server holds for one Scratch page. */
export interface Yes {
  /** What the page names it by. */
  id: string
  /** For how many seconds more it holds; none before it is said. */
  left_s: number | null
  /** For how many it holds once it is said. */
  holds_s: number
}
/** What a statement can run on, and for how long more the page's own yes holds for the one it named. */
export interface OnWhat { profiles: (Profile & { engine: string })[]; left_s: number | null }
/** A text that ran last, once, with how its newest run went. */
export interface LastText {
  sql: string
  /** False for one that a password was left out of: it can't run again as it was. */
  whole: boolean
  /** None of one that ran over the lakes. */
  profile: string | null
  environment: string | null
  run_id: string
  status: string
  started_at: string
}

export const ENGINES = ['oracle', 'postgres', 'sqlite'] as const
/** The engine of a query over the lakes of its level, which runs with no profile. */
export const OVER_LAKES = 'lakes'

/** The names that the tenant keeps of a profile's tables. */
export interface ProfileNames {
  /** `elsewhere`: the profile points somewhere else since they were read. */
  state: 'none' | 'kept' | 'elsewhere'
  count: number
  loaded_at: string | null
  /** There are more tables than are kept. */
  more: boolean
  /** Tables that are not among them because their names can't be typed. */
  left_out: number
  /** What this answer is; the next one has only what is new since (not `whole`). */
  mark: string | null
  whole: boolean
  tables: readonly ProfileTable[]
  /** The call that loads them now, which any page may have started. */
  loading: string | null
}
/** The names of the lakes' tables, as a box over the lakes offers them. */
export interface LakeNames {
  /** What the tables are; the same as before when the page has them (`same`). */
  mark: string
  same?: true
  /** By their names alone while some are `left`. */
  tables?: LakeTable[]
  /** Tables whose columns are still to be read; null while nobody knows which there are. */
  left: number | null
  /** Those that can't be read, and those that have more columns than there is room for. */
  lost: number
  over: number
}
