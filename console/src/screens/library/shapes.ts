// What the console says of library files (src/toft/console/screens/library.py).
import type { Issue } from '../../api'
import { near, shortDay } from '../../days'
import { visible } from '../../text'
import { midnight, wholeMoment } from '../../time'

/** How a file is shown: by what is in it, whatever its name says. */
export type Kind = 'pdf' | 'image' | 'text' | 'other'

/** A file in the list. One whose adding stopped halfway has a title and nothing more. */
export interface Line {
  id: string
  title: string
  kind: string | null
  type: string | null
  name: string | null
  bytes: number | null
  size: string | null
  source: string | null
  tags: string[]
  links: number
  level: string
  /** `trashed` for one in the trash, which goes for good at `restore_by`. */
  status: string
  restore_by: string | null
  /** Whether its file is not where toft keeps it. */
  missing: boolean
  added_at: string | null
  updated: string
}
/** A document that shows a file (`![[...]]`) or only names it (`[[...]]`). */
export interface Use { id: string; title: string; kind: string | null; status: string; shows: boolean }
export interface Found { files: Line[]; uses: Record<string, Use[]>; more: boolean }

/** Where a document names it: the link as it is written, and the text around it. */
export interface Place { before: string; link: string; after: string; shows: boolean }
export interface PlacedUse extends Use { places: Place[]; times: number }
export interface LibraryFile {
  id: string
  title: string
  kind: string
  type: string
  name: string
  bytes: number
  size: string
  source: string | null
  tags: string[]
  /** What shows it in a document: `![[its title]]`; null for one whose title is another's by now. */
  embed: string | null
  path: string | null
  missing: boolean
  /** Whether it is no longer the file that was added. */
  changed: boolean
  level: string
  read_only: boolean
  status: string
  restore_by: string | null
  added_at: string
  updated_at: string
  uses: PlacedUse[]
}
/** The start of a file that is a text: `cut` of its lines were too long for a page. */
export interface Lines { lines: string[]; cut: number; whole: boolean; encoding: string; sure: boolean }

/** What a file that is to be added is, as a page tells it. */
export interface Offered { name: string; bytes: number; sha256?: string | null; title?: string }
/** The library file that holds the same already. */
export interface There { id: string; title: string; status: string; missing: boolean; embed: string | null }
/** The file that documents show by a title, and that would not be the one they show any more:
 * `by` says how many documents do. */
export interface TakesOver { id: string; trashed: boolean; documents: number; by: string }
/** What adding a file would do: `free` is a title nobody has, when its own is taken, or documents
 * show another file by it. */
export interface Planned {
  title: string | null
  free: string | null
  there: There | null
  same_size: boolean
  asks: boolean
  refused: Issue | null
  title_refused: Issue | null
  takes_over: TakesOver | null
}
export interface Plan { files: Planned[]; most: number; asks_above: number }
/** A file at a path of this computer. */
export interface Looked { name: string; path: string; source: string; bytes: number; size: string; sha256: string | null }

/** What came of adding a file: `added` is false for one that was there. */
export interface Added { id: string; title: string; name: string; size: string; added: boolean; moved: boolean; embed: string | null; status?: string }

/** The call of a preset that a text shows, and its last run at the level of the page. */
export interface Card {
  operation: string | null
  last_status: string | null
  last_run_at: string | null
  last_run: string | null
  /** Whether it can run now. */
  runs: boolean
  /** Of one of personal's, which no tenant runs: whether the tenant has one of that name. */
  own: boolean
}
/** What a `![[link]]` of a text shows: of anything but a library file, only its name, `is` and a
 * document's `kind`; of a preset its `preset` too, null when it is put away or could not be read. */
export interface Shown {
  id: string
  title: string
  is: string
  /** The file's own name. */
  name: string | null
  kind: string | null
  type: string | null
  size: string | null
  status: string
  restore_by: string | null
  missing: boolean
  preset?: Card | null
}

/** What stands in a text where a file is not there to show; '' for one that is. */
export function inPlaceOf({ title, status, restore_by, missing }: Pick<Shown, 'title' | 'status' | 'restore_by' | 'missing'>): string {
  if (status === 'trashed') return `${briefly(visible(title))} is in the trash until ${goneOn(restore_by)}.`
  return missing ? `The file of ${briefly(visible(title))} is missing.` : ''
}

/** A title without the level it is of: a tenant's page says that beside it. */
export const bareOf = (title: string): string => title.replace(/^personal:/, '')
/** A title in a sentence. */
export const briefly = (title: string): string => {
  const bare = bareOf(title)
  return `“${bare.length > 60 ? `${bare.slice(0, 58).trim()}…` : bare}”`
}
export const counted = (count: number, what: string): string => `${count.toLocaleString('en-US')} ${what}${count === 1 ? '' : 's'}`

/** The day of a moment, and of one today its time: `Today 09:12`, `Thu 24 Dec`. */
export function dayAt(iso: string | null, now = midnight()): string {
  if (!iso) return '–'
  const moment = wholeMoment(iso)
  const day = near(moment.slice(0, 10), now)
  return `${day.charAt(0).toUpperCase()}${day.slice(1)}${day === 'today' ? ` ${moment.slice(11, 16)}` : ''}`
}
/** The day one in the trash goes for good. */
export const goneOn = (iso: string | null): string => (iso ? shortDay(wholeMoment(iso).slice(0, 10), midnight()) : '–')
