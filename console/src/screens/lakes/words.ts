// How the pages of the lakes say a number, a moment, and who wrote a version.
import { visible } from '../../text'
import { timed } from '../../time'
import { madeBy, openedBy } from '../runs/filters'
import type { Maker, Ran, Written } from './shapes'

export const number = (n: number): string => n.toLocaleString('en')
export const many = (n: number, one: string): string => `${number(n)} ${one}${n === 1 ? '' : 's'}`
/** `by pipeline.run`, `from a notebook`; '' when that is not known: history lost the run, or it is
 * personal's, which a tenant does not read. */
export function writer({ outside, run_id: id }: Pick<Written, 'outside' | 'run_id'>, write: Ran | undefined): string {
  if (outside) return 'by a program outside toft'
  return write && write.run_id === id ? visible(madeBy(write)) : ''
}
/** Who made a version: `pipeline orders_daily`, `notebook sales.ipynb`, `the CLI`; '' when it is not known. */
export function maker(made: Maker | null): string {
  if (!made) return ''
  const { parent_operation: parent, parent_about: of, opened_by: opener, notebook } = made
  if (parent) return parent === 'pipeline.run' && of ? `pipeline ${of}` : parent
  return opener === 'notebook' && notebook ? `notebook ${notebook}` : opener ? openedBy(opener) : ''
}
/** `yesterday 06:31 by pipeline.run`, for `TimedWords`. */
export const written = (of: Pick<Written, 'at' | 'outside' | 'run_id'>, write: Ran | undefined): string =>
  [timed(of.at), writer(of, write)].filter(Boolean).join(' ')
/** The first sentence of a note, for a list. */
export const firstOf = (note: string): string => /^.*?[.!?](?=\s|$)/s.exec(note.trim())?.[0] ?? note.trim()
/** A table of personal's, as a tenant names it, by its own name. */
export const bare = (table: string): string => table.replace(/^personal:/, '')
/** What reads a table of personal's from a tenant, where its name alone is none of the tenant's. */
export const readInTenant = (table: string): string => `s.personal.dataset.fetch_all(table="${table}")`
