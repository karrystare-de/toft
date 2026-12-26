// What the console says of a level's Inbox (src/toft/console/screens/inbox.py).
import type { Kind } from './capturing'

/** What the server says of one that was captured. `name`: its title, or the log's. */
export interface Captured {
  id: string
  name: string
  kind: Kind
  /** Whether anything was kept: not when the Library has the file already. */
  added?: boolean
  /** It was sent before, and that made it: its answer never came. */
  already?: boolean
  due?: string | null
  tags?: string[]
  /** Of a line in the log: its day, and the time in front of it. */
  day?: string
  at?: string
}

/** One that waits to be sorted. */
export interface Capture {
  id: string
  type: string
  name: string
  /** What it is now: `task`, `file`, or a kind of document. */
  kind: string
  /** Of a task that is over: `done` or `dropped`. */
  status: string | null
  captured: string
  due: string | null
  /** With a comma and a space between them. */
  tags: string
  /** What it is best filed as, the initiative that goes with it, and why; null when nothing says so. */
  suggested: string | null
  initiative: string | null
  initiative_id: string | null
  why: string | null
}
/** `waiting`: how many there are, shown or not. `kinds`: what a document can be, besides a task. */
export interface Found { captures: Capture[]; waiting: number; kinds: string[] }
/** What became of some that were filed or deleted, and what a dry run says would. */
export interface Sorted {
  changed: number
  left: number
  dry_run: boolean
  /** `now`: null for one that stays; `why` says why. */
  captures: { id: string; name: string; was: string; now: string | null; initiative: string | null; changes: boolean; why: string | null }[]
  undo?: string | null
}
