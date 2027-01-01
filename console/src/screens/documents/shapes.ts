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
  /** Of its last change, as an artifact's line has it. */
  mark: string
  /** Until when one in the trash can be brought back. */
  restore_by: string | null
  level: string
}
/** Its title without its level, which stands beside it. */
export const titleOf = ({ title }: { title: string }): string => title.replace(/^personal:/, '')
export interface Found { documents: Line[]; more: boolean }
/** One whose text has what was typed, and its title not all of it. */
export interface InText {
  id: string
  title: string
  kind: string
  /** The line of its last version that has it, what was found between `**`s. */
  snippet: string
  tags: string[]
  stage: string | null
  status: string
  updated: string
  level: string
}
export interface FoundInTexts { documents: InText[]; more: boolean }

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
export interface Drafted extends Merged, Unplaced { kept: boolean; edit: number; draft: boolean; draft_at: string | null; latest: number }
export interface Saved extends Version, Merged, Unplaced { new: boolean; kept: boolean; edit: number; draft_kept_as?: number; was_named?: string }
/** What renaming one changed: the documents that say its title. */
export interface Renamed { changed: number }
/** What toft put behind lines of the document that a text sent since has not (`toft_docs.writing.Written`). */
export interface Unplaced { unplaced?: string[] }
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
export interface Named {
  id: string; type: string; name: string; status: string; kind: string | null; heading: string | null
  /** Whether it is in the trash, or was deleted. */
  gone: boolean
}
/** Those that have a trash, by the screen that restores them. */
export const TRASHES: Record<string, string> = { document: 'documents', library_file: 'library' }
/** What to say of one that is gone. */
export const goneIs = (type: string): string => (TRASHES[type] ? 'is in the trash' : 'was deleted')
/** What a link leads to, in a few lines. `section`: whether it has the one that is named, null for none. */
export interface Preview {
  names: Named | null
  text: string
  /** Whether that is not all. */
  more: boolean
  section: boolean | null
  facts: { status?: string; due?: string; priority?: string; waiting_for?: string; engine?: string }
  /** Why the rest of it can't be said. */
  problem?: { message: string }
}
/** The links of a document that lead nowhere, as its text is at its `edit`, and how many `more`. */
export interface BrokenLinks { edit: number; places: Broken[]; more: number }
/** One of them: `link` stands there with its brackets, on its line behind so many letters. */
export interface Broken {
  line: number
  letter: number
  link: string
  before: string
  after: string
  /** `nobody` has the name; it is in the `trash`, or was deleted; it has no such `section`. */
  why: string
  /** What it names all the same, and the section that this has not. */
  of: Pick<Named, 'id' | 'type' | 'name' | 'kind' | 'status'> | null
  section: string | null
  fixes: Fix[]
  /** The title of a new document that it would lead to. */
  new: string | null
}
/** What may stand there instead: `link`, which leads to `name`, at its `section` if it says one. */
export interface Fix extends Pick<Named, 'id' | 'type' | 'name' | 'kind'> { link: string; section?: string; level: string | null }
/** Where the text of each document says a link to this one: the first of them, and how many there are. */
export interface Backlinks { sources: Record<string, { places: { before: string; link: string; after: string; shows: boolean }[]; times: number }> }
/** Where other texts say the title of this document in plain words; `why` it was not looked for. */
export interface Unlinked {
  why: 'no_letters' | 'another' | null
  read_only: boolean
  documents: Saying[]
  more: boolean
}
/** One of those texts, as it is at its `edit`: the first places in it, and how many `more` there are. */
export interface Saying { id: string; title: string; kind: string; edit: number; places: PlainWords[]; more: number }
export interface PlainWords { start: number; end: number; before: string; words: string; after: string }
/** What was linked: `grew` is by how much what stands behind it in the text moved. */
export interface Mentioned { id: string; edit: number; start: number; grew: number }
/** What a `[[` may go on with: each with what is between the brackets of the link that leads to it; and so
 * the document that would be made, when nothing is called what is typed. */
export interface Linkable {
  names: { id: string; type: string; name: string; status: string; kind: string | null; level: string; read_only: boolean; link: string }[]
  new: { title: string; link: string } | null
}
export interface Aside { mine: number; theirs: number; edit: number }
