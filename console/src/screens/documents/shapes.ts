// What the console says of documents (src/toft/console/screens/documents.py).

/** A document in a list. A date is the server's, in UTC. */
export interface Line {
  id: string
  title: string
  kind: string
  /** Its kind's own field, if it has one: a decision's status, an idea's or a design's stage. */
  state: string | null
  tags: string[]
  links: number
  version: number
  /** Whether it has text that is no version yet. */
  draft: boolean
  status: string
  updated: string
  /** Until when one in the trash can be brought back. */
  restore_by: string | null
  level: string
}
/** Its title without its level, which stands beside it. */
export const titleOf = ({ title }: { title: string }): string => title.replace(/^personal:/, '')
export interface Found { documents: Line[]; more: boolean }

/** One document, and its text. */
export interface Document {
  id: string
  title: string
  kind: string
  fields: Record<string, string>
  /** What it has of the fields that the level's own template added; one that is not set is not here. */
  own_fields: Record<string, string>
  tags: string[]
  description: string | null
  level: string
  read_only: boolean
  status: string
  restore_by: string | null
  created_at: string
  updated_at: string
  /** The version the text is of; null when it is the draft. */
  version: number | null
  latest: number
  versions: number
  draft: boolean
  draft_at: string | null
  /** Goes up with each change of the text. */
  edit: number
  /** Where its cursor was last; null when nobody opened it yet. */
  place: { line: number; letter: number } | null
  /** Null when it was asked for `unless_edit`, and is still that one. */
  text: string | null
  /** Whether only names in its links changed since that one: what it links to has another title. */
  renamed: boolean
}
export interface Version {
  version: number
  name: string | null
  saved_at: string
  bytes: number
  added: number
  removed: number
}
export interface Versions { versions: Version[]; more: boolean }
export interface Diff {
  a: number
  b: number
  added: number
  removed: number
  coarse: boolean
  diff: string
}
export interface KindField { name: string; help: string; choices: string[]; default: string | null }
export interface Kind { name: string; about: string; fields: KindField[]; template: string; dated: boolean }
export interface Words {
  kinds: Kind[]
  settings: { version_after_s: number }
}

/** A document that was just made. */
export interface Made { id: string; title: string; version: number; edit: number }
/** What a text that was sent says back. `text`: as it is kept, when toft changed something in it,
 * which is only names when it was `renamed`. */
interface Merged { text?: string; renamed?: boolean }
export interface Drafted extends Merged, Unlinked { kept: boolean; edit: number; draft: boolean; draft_at: string | null; latest: number }
export interface Saved extends Version, Merged, Unlinked { new: boolean; kept: boolean; edit: number; draft_kept_as?: number; was_named?: string }
/** What renaming one changed: the documents that say its title. */
export interface Renamed { changed: number }
/** What toft put behind lines of the document that a text sent since has not (`toft_docs.writing.Written`). */
export interface Unlinked { unlinked?: string[] }
/** What `docs.make_task` says: the task that a line of a checklist became, and the link that is behind
 * the line now. */
export interface MadeTask {
  task: string
  task_title: string
  due: string | null
  link: string
  undo: string
  edit: number
}
/** What `docs.add_sections` says: each section of its template that a document has not, where it goes, and
 * whether the call adds it. One that `was_there` an earlier version had. */
export interface MissingSections {
  template: string; added: number; changed: boolean
  missing: { section: string; where: string; was_there: boolean; adds: boolean }[]
}
/** What a `[[link]]` names. */
export interface Named { id: string; type: string; name: string; status: string; kind: string | null; heading: string | null }
export interface Aside { mine: number; theirs: number; edit: number }
