// How the pages of the lakes say a number, a moment, and who wrote a version.
import { visible } from '../../text'
import { startedAt } from '../../time'
import { madeBy } from '../runs/filters'
import type { Ran, Written } from './shapes'

export const number = (n: number): string => n.toLocaleString('en')
export const many = (n: number, one: string): string => `${number(n)} ${one}${n === 1 ? '' : 's'}`
/** `by pipeline.run`, `from a notebook`; '' when that is not known: history lost the run, or it is
 * personal's, which a tenant does not read. */
export function writer({ outside, run_id: id }: Pick<Written, 'outside' | 'run_id'>, write: Ran | undefined): string {
  if (outside) return 'by a program outside toft'
  return write && write.run_id === id ? visible(madeBy(write)) : ''
}
/** `yesterday 06:31 by pipeline.run`. */
export const written = (of: Pick<Written, 'at' | 'outside' | 'run_id'>, write: Ran | undefined): string =>
  [startedAt(of.at), writer(of, write)].filter(Boolean).join(' ')
/** The first sentence of a note, for a list. */
export const firstOf = (note: string): string => /^.*?[.!?](?=\s|$)/s.exec(note.trim())?.[0] ?? note.trim()
/** A table of personal's, as a tenant names it, by its own name. */
export const bare = (table: string): string => table.replace(/^personal:/, '')
/** What reads a table of personal's from a tenant, where its name alone is none of the tenant's. */
export const readInTenant = (table: string): string => `s.personal.dataset.fetch_all(table="${table}")`
