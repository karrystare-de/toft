// What the server says of Use here (`toft.console.screens.use`), and where its things open.
import type { Issue } from '../../api'
import { pageIn } from '../../levels'
import { inWords } from '../../text'
import { startedAt } from '../../time'
import { openIn, type Opened } from '../artifacts/address'

/** The types of what a tenant takes a copy of; a design is a document. */
const USED = ['document', 'query', 'pipeline', 'preset']
export const isUsed = (type: string | null): boolean => !!type && USED.includes(type)

/** Something of personal's, as a tenant sees it: `id` and `name` have `personal:` before them.
 * `kind`: a document's. */
export interface Theirs { id: string; type: string; name: string; status?: string; kind?: string | null }
/** What a copy would be. */
export interface Look {
  type: string
  /** What it is called in personal now. */
  name: string
  revision: string
  /** Whether that name is taken in the tenant, and then a free one. */
  taken: boolean
  free: string | null
  /** What the copy names: whether the tenant has it (null: nobody can say), and the command that gets it. */
  names: { type: string; name: string; here: boolean | null; get: string | null }[]
  /** What stays behind, in sentences. */
  notes: { note: string }[]
  earlier: { id: string; name: string; status: string; revision: string }[]
  /** Why the tenant would take none. */
  problem: string | null
}
/** The copy that was made. */
export interface Copied { id: string; type: string; name: string; warnings?: Issue[] }
/** What a copy was made of, as it is now; what is gone has no name and no type. */
export interface Original {
  id: string
  type: string | null
  name: string | null
  status: string
  revision: string
  newest: string | null
  changed: boolean
}

export const bare = (name: string): string => name.replace(/^personal:/, '')

const BY_NAME: Record<string, string> = { query: 'queries', preset: 'presets' }
/** The page that shows it: a design has its own, and a query and a preset while they are active. */
export function showing(level: string, of: Opened & { kind?: string | null }): string {
  if (of.type === 'document' && of.kind === 'design') return pageIn(level, 'design', of.id)
  const screen = (of.status ?? 'active') === 'active' ? BY_NAME[of.type ?? ''] : undefined
  return screen && of.name ? pageIn(level, screen, of.name) : openIn(level, of)
}

/** One of its revisions, in words: `rev 2`, `version 3`; a preset has only when it was saved. */
export function revisionOf(type: string | null, revision: string): string {
  if (type === 'preset') return `as it was saved ${startedAt(revision)}`
  return `${type === 'document' ? 'version' : 'rev'} ${revision}`
}
/** `the lake table orders` */
export const theOne = (type: string, name: string): string => `the ${inWords(type)} ${name}`
