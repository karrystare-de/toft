// What the server says of saved queries and of the rows they give (src/toft/console/screens/
// queries.py and cursors.py).
import type { Issue } from '../../api'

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
  batches: number
  rows: number
  batch: { number: number; columns: Column[]; rows: Cell[][] } | null
}
export interface BegunRows {
  problems: { field: string; message: string; hint: string }[]
  asks: string[]
  started: string | null
}

export const ENGINES = ['oracle', 'postgres', 'sqlite'] as const
/** A bind as the engine's SQL has it. */
export const bindIn = (engine: string, name: string): string => (engine === 'postgres' ? `%(${name})s` : `:${name}`)
