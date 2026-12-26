// What the console says of templates (src/toft/console/screens/templates.py).
import type { Told } from '../../undos'

/** A field of a kind: a word out of some. `own`: of the level's own template, and not built in. */
export interface Field { name: string; help: string; choices: string[]; default: string; own: boolean }
/** One in the list. */
export interface Line {
  /** toft's own word for it, `data pipeline`; from a tenant, personal's have `personal:` before it. */
  name: string
  kind: string
  about: string
  /** Whether it is the level's own; the others are built in, and have no version, time and id. */
  own: boolean
  version: number | null
  saved_at: string | null
  id: string | null
  sections: { title: string; about: string }[]
  fields: Field[]
  /** What is filled in as a document is made: `date`, `title`, `initiative`. */
  fill_ins: string[]
}
export interface Ours extends Line {
  /** How many documents the level has of its kind; of a design's, made of this one. */
  documents: number
  /** Whether something is typed for it and not saved. */
  draft: boolean
}
/** What a tenant has of its own where personal has one too, and whether it is a copy of that. */
export type Here = { version: number; is_copy: boolean } | null
export interface Theirs extends Line { read_only: boolean; here: Here }
export interface Templates { templates: Ours[]; personal: Theirs[] }

/** One, on its page. */
export interface Template extends Line {
  text: string
  /** The last version the level ever had of its own, also after it went back to the built-in one. */
  latest: number
  builtin_sections: string[]
  level: 'tenant' | 'personal'
  read_only: boolean
  documents: number | null
  here: Here
}
export interface Version { version: number; in_use: boolean; saved_at: string; bytes: number; fields: number }
/** What a save did. */
export interface Saved extends Told { template: string; kind: string; version: number | null; was: number | null; changed: boolean }

/** Its name as its draft has it: `data-pipeline`. */
export const wordOf = (name: string): string => name.replaceAll(' ', '-')
export const bare = (name: string): string => name.replace(/^personal:/, '')
export const capital = (text: string): string => text.replace(/^(?:api$|.)/, (first) => first.toUpperCase())
export const many = (count: number, what: string): string => `${count.toLocaleString('en')} ${what}${count === 1 ? '' : 's'}`
/** What one that is made of it is called: `decision document`, `data pipeline design`. */
export const documentOf = ({ name, kind }: Pick<Line, 'name' | 'kind'>): string => `${bare(name)} ${bare(name) === kind ? 'document' : 'design'}`
/** The operation that saves one, whose draft holds what is typed. */
export const SAVE = 'docs.template_save'
