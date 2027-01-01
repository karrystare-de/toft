// What the console says of artifacts (src/toft/console/screens/artifacts.py).
import type { Issue } from '../../api'
import type { Count } from '../../counts'

/** An artifact in a list, with its wide columns. A date is the server's, in UTC. */
export interface Line {
  id: string
  type: string
  name: string
  status: string
  stage: string | null
  tags: string
  kind: string | null
  level: string
  read_only: boolean
  classification: string | null
  module: string
  links: number
  broken: boolean
  /** It waits in the Inbox. */
  unsorted: boolean
  created_at: string
  updated_at: string
  /** Of its last change, which its time alone does not say: two may be of one millisecond. */
  mark: string
}
export interface Found { artifacts: Line[]; more: boolean }
export interface ArtifactCount extends Omit<Count, 'runs'> { artifacts: number }
export interface Words { types: { type: string; module: string }[]; stages: string[]; links: string[] }

/** What a search found, and where: `snippet` has `**` around each match. */
export interface Hit {
  id: string
  type: string
  name: string
  level: string
  status: string
  snippet: string
  kind: string | null
  stage: string | null
  tags: string
  updated_at: string
  read_only: boolean
  /** Whether `snippet` is a line of its text, a document's: it opens there. */
  in_text?: boolean
}
export interface Hits { artifacts: Hit[]; more: boolean }

export interface Kept {
  id: string
  type: string
  name: string
  status: string
  kind: string | null
  at: string
  /** Whether it is in the trash, or was removed. */
  gone?: boolean
}
export interface View {
  name: string
  filter: Record<string, unknown>
  columns: string[]
  sort: string | null
  pinned: boolean
  /** How many it shows; null for one this toft can't run any more. */
  artifacts?: number | null
}
export interface Saved { views: View[]; pins: Kept[]; recent: Kept[] }

export interface Artifact {
  id: string
  type: string
  name: string
  module: string
  description: string | null
  tags: string[]
  kind: string | null
  stage: string | null
  status: string
  superseded_by: string | null
  /** It waits in the Inbox. */
  unsorted: boolean
  classification: string | null
  made_in: string | null
  created_at: string
  updated_at: string
  links_out: number
  links_in: number
}
export interface Link {
  link_id: string
  direction: '->' | '<-'
  type: string
  /** The other end: an artifact's id, or `run:ID`. */
  id: string
  /** Its type, `run`, or `-` when it can't be read. */
  end_type: string
  /** A document's: `decision`, `note`. */
  kind: string | null
  name: string
  /** Its status; `missing` when it is gone, `unread` when its level could not be read. */
  status: string
  /** `owner`, or the module that wrote it. */
  written_by: string
}
/** The projects among those that link to it, by which it is built: not those that are gone. */
export const implementing = (links: readonly Link[]): Link[] => links.filter(({ direction, type, end_type, status }) =>
  direction === '<-' && type === 'implements' && end_type === 'project' && !['missing', 'trashed'].includes(status))
/** Where the thing is that an artifact stands for: `away` when its module, which archived it for that,
 * says no more. `until` and `restore` are of one in the trash; `restore` is null once nothing does. */
export interface Whereabouts { state: 'there' | 'trash' | 'gone' | 'away'; until: string | null; restore: string | null }
export interface ArtifactPage {
  whereabouts: Whereabouts
  /** What is still open of it, as a move to a later stage warns of it. */
  unfinished: Issue[]
  artifact: Artifact
  superseded_by: { id: string; name: string | null; type: string | null; kind: string | null; status: string } | null
  links: Link[]
}
