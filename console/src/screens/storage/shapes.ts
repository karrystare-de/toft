import type { Issue } from '../../api'
import type { Values } from '../search/form'

/** What is known of what a scope takes: nothing yet, or its bytes and when they were counted. */
export interface Sized {
  bytes: number | null
  sized_at: string | null
  size_problem: Issue | null
}
export interface ScopeLine extends Sized {
  id: string
  name: string
  kind: string
  status: string
  classification: string | null
  /** The module it belongs to; null: the owner's own. */
  owner: string | null
  purpose: string | null
  updated_at: string
  /** Why a temp scope could not be removed. */
  discard_problem?: string | null
}
export interface Trash { entries: number; bytes: number; oldest: string | null; trash_days: number }
export interface Scopes {
  scopes: ScopeLine[]
  /** Personal's, beside a tenant's own. */
  personal: ScopeLine[]
  trash: Trash
  /** How many sizes are still to come. */
  left: number
}
export interface OneScope {
  scope: ScopeLine & { scoped_path: string; created_at: string; alias: string | null; made_for?: string; fix?: string }
  /** The level it is of: personal's scopes show in a tenant too. */
  level: string
  left: number
}
export const COUNTED = 1000
export interface Entry {
  name: string
  kind: string
  bytes: number | null
  /** How many entries a folder has: storage counts no further than `COUNTED`. */
  entries: number | null
  modified: string | null
  /** Why toft can't open it. */
  why: string | null
}
export interface Folder { scope: string; dir: string; entries: Entry[]; total: number; more: boolean }
export interface Used { scopes: number; bytes: number; left: number }

/** A command that a fix names: to copy, and with an `operation` to run here, its form filled in. */
export interface Fix {
  command: string
  operation: string | null
  level: string | null
  values: Values | null
  /** The words of it that stand for the reader's own. */
  fill: string[]
  /** All it does is answer, and a page shows no answer of a call: it is only to copy. */
  only_answers: boolean
  /** An archived level refuses it. */
  changes: boolean
  /** It works in the folder the console was started in, or in toft's checkout. */
  folder: boolean
  checkout: boolean
}
export interface Finding extends Issue { kind: string; fixes: Fix[] }
export interface Doctor {
  operation: string
  /** `waiting`, `running` (for so many `seconds`), `ok`, `found`, or how it failed. */
  state: string
  seconds: number | null
  issues: Finding[]
  /** Findings that are not among `issues`. */
  more: number
}
/** A backup, as `toft backup list` shows it. */
export interface Backup {
  name: string
  made_at: string
  bytes: number
  catalogs: number
  files: number
  secrets: number
  /** Nothing of the level is missing in it. */
  whole: boolean
  left_out: number
  /** What was put into it and is in its folder no more. */
  gone: string | null
  /** The level as it was before a restore. */
  replaced: boolean
  /** Made in another TOFT_HOME, or on another machine. */
  elsewhere: boolean
  /** Secrets are in it, which its passphrase opens. */
  needs_passphrase: boolean
  /** Dated later than now. */
  ahead: boolean
}
export interface Backups { backups: Backup[]; dir: string; keep_last: number }
export interface Look { at: string; going: boolean; doctors: Doctor[] }
/** One entry of the trash. */
export interface TrashEntry {
  trash_id: string
  /** Where it was, or what a lake table was called. */
  name: string
  kind: string
  bytes: number
  deleted_at: string
  /** Days that it is still kept; none: a plain `storage gc` would take it now. */
  days_left: number
  /** The operation that puts it back; null for what its own module alone brings back. */
  back: string | null
}
/** Which entries: all, those that are past their days, and those that are still kept. */
export type Which = 'all' | 'past' | 'kept'
export interface TrashFound {
  trash: TrashEntry[]
  more: boolean
  /** Of what the words leave. */
  counts: Record<Which, number>
  /** Of the whole trash, and how many of them are past their days. */
  entries: number
  bytes: number
  past: number
  trash_days: number
}
/** What would go for good: every one by its id, and the first by their names. */
export interface Going { ids: string[]; bytes: number; first: Pick<TrashEntry, 'name' | 'kind' | 'bytes'>[] }
export interface Emptying { past: Going; all: Going; trash_days: number }
/** What helps when an entry can't be put back: a free name, or its scope's own entry. */
export interface Help { free: string | null; scope_trash_id: string | null }
