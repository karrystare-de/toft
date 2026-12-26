// What the server says of the levels side by side, as `screens/everywhere.py` answers it: numbers,
// moments and days, and no word of a tenant.

/** What a level holds now, by its kind; null: it can't be read. */
export type Kind =
  | 'documents' | 'tasks' | 'open_tasks' | 'projects' | 'lake_tables' | 'runtimes' | 'scopes' | 'profiles' | 'queries'
  | 'pipelines' | 'lookups'

/** What its files take, which is asked of one level at a time, as it reads every folder. */
export interface Sizes {
  bytes: number | null
  /** The same in words: `3.0 MiB`. */
  size: string | null
  /** What of it is lakes. */
  lake_bytes: number | null
  /** Folders and links that could not be counted. */
  unread_folders: number | null
}
export interface Held extends Record<Kind, number | null>, Partial<Sizes> {
  name: string
  status: string
  created_at: string
  archived_at: string | null
  /** When something was last done there. */
  last_active: string | null
}

export type By = 'day' | 'week' | 'month'
/** What was done in a level in one day, week or month, and how it was as that ended. */
export interface Stretch extends Record<Counted, number | null>, Partial<Record<Grown, number | null>> {
  level: string
  /** One of `By`. */
  by: string
  /** Its first day. */
  begins: string
}
export type Counted = 'runs' | 'failed' | 'job_seconds' | 'done' | 'open' | 'overdue' | 'created' | 'changed'
export type Grown = 'lake_size' | 'lake_growth'

/** What of a level can't be read: a module's part, or all of it (null). */
export interface Unread { level: string; module: string | null; code: string }
export interface Numbers { at: string; levels: Held[]; trends: Stretch[]; unread: Unread[] }
