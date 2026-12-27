// What the server says of Use here (`toft.console.screens.use`).
import type { Issue } from '../../api'
import { inWords } from '../../text'
import { timed } from '../../time'
import type { Told } from '../../undos'

/** The types of what a tenant takes a copy of; a design is a document. */
const USED = ['document', 'query', 'pipeline', 'preset', 'template']
export const isUsed = (type: string | null): boolean => !!type && USED.includes(type)

/** Something of personal's, as a tenant sees it: `id` and `name` have `personal:` before them.
 * `kind`: a document's. */
export interface Theirs { id: string; type: string; name: string; status: string; kind: string | null }
/** What there is to pick from in one list; `copy`: the newest one that the tenant has of it. `more`: of a
 * type there are more than show, which `words` finds. */
export interface FromPersonal { theirs: { id: string; type: string; name: string; copy: { id: string; name: string } | null }[]; more: boolean }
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
  /** Whether personal has another thing of this name: a command then says the type. */
  ambiguous: boolean
  /** The revisions of personal's that it keeps to, and the copy does not (no name: of what it does
   * not say). `how` to keep to one again, and the command that shows what there is to keep to. */
  pins: { type: string; name: string; revision: string; how: string; command: string | null }[]
  /** What stays behind, in sentences. */
  notes: { note: string }[]
  earlier: { id: string; name: string; status: string; revision: string }[]
  /** Why the tenant would take none. */
  problem: string | null
}
/** The copy that was made. */
export interface Copied extends Told { id: string; type: string; name: string; warnings?: Issue[] }
/** What a copy was made of, as it is now; what is gone has no name and no type, and neither has what
 * can't be read. `why`: what of it can't be read, and what to do. */
export interface Original {
  id: string
  type: string | null
  kind: string | null
  name: string | null
  status: string
  revision: string
  newest: string | null
  changed: boolean
  why: string | null
}

export const bare = (name: string): string => name.replace(/^personal:/, '')

/** One of its revisions, in words: `rev 2`, `version 3`; a preset has only when it was saved, for `TimedWords`. */
export function revisionOf(type: string | null, revision: string): string {
  if (type === 'preset') return `as it was saved ${timed(revision)}`
  return `${type === 'document' || type === 'lake_table' || type === 'template' ? 'version' : 'rev'} ${revision}`
}
/** `the lake table orders` */
export const theOne = (type: string, name: string): string => `the ${inWords(type)} ${name}`
