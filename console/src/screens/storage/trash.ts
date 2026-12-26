// The trash of a level: its entries in words, and the calls that put one back and that empty it.
import { type Failure, failureOf, type Issue } from '../../api'
import { humanSize } from '../../size'
import type { Run, Told } from '../../undos'
import { make } from '../search/started'
import type { Started } from '../search/form'
import type { Emptying, TrashEntry } from './shapes'

export const counted = (n: number): string => `${n.toLocaleString('en-US')} ${n === 1 ? 'entry' : 'entries'}`
export const days = (n: number): string => `${n} day${n === 1 ? '' : 's'}`
/** What an entry takes; a link has no size of its own. */
export const sizeOf = ({ kind, bytes }: Pick<TrashEntry, 'kind' | 'bytes'>): string => (kind === 'link' ? 'a link' : humanSize(bytes))
/** A name as its folders and its last part. */
export const partsOf = (name: string): [folders: string, last: string] => {
  const cut = name.lastIndexOf('/') + 1
  return [name.slice(0, cut), name.slice(cut)]
}

/** Where something came back to: a scope, what is at `path` in one, or a lake table. */
export interface Back { scope: string; path: string | null; table: string | null }
/** Put an entry back where it was, or under another last name (`as`). `note`: what is another than it
 * was, of a lake whose alias was taken. */
export async function putBack(level: string, operation: string, trash_id: string, as?: string): Promise<Told & { back: Back; note: string | null; warnings: Issue[] }> {
  const { report, runs_made, warnings = [] } = await make(level, operation, { trash_id, ...(as === undefined ? {} : { as_: as }) })
  const text = (value: unknown) => (typeof value === 'string' ? value : null)
  return { runs_made, warnings, note: text(report?.note), back: { scope: text(report?.scope) ?? '', path: text(report?.path), table: text(report?.table) } }
}
export const nameOf = ({ scope, path, table }: Back): string => table ?? [scope, path].filter(Boolean).join('/')

const AT_ONCE = 2000 // entries that one call names: run history keeps their ids, and a request takes them
/** What went, and why no more did, when one call of several was refused. */
export interface Gone extends Told { entries: number; bytes: number; warnings: Issue[]; stopped?: Failure }
/** Empty the trash of the entries that a question named, and of no other. */
export async function empty(level: string, which: 'past' | 'all', going: Emptying): Promise<Gone> {
  const { ids } = going[which]
  const runs_made: Run[] = []
  const warnings: Issue[] = []
  let [entries, bytes] = [0, 0]
  for (let at = 0; at < ids.length; at += AT_ONCE) {
    // those that are past their days are so without a word: it is storage that says how many they are
    let now: Started
    try {
      now = await make(level, 'storage.gc', { only: ids.slice(at, at + AT_ONCE), ...(which === 'all' ? { older_than: '0s' } : {}) })
    } catch (error) {
      if (!at) throw error // nothing went
      return { runs_made, entries, bytes, warnings, stopped: failureOf(error) }
    }
    entries += now.cut?.emptied ?? (now.report?.emptied as unknown[] | undefined)?.length ?? 0
    bytes += Number(now.report?.total_bytes ?? 0)
    runs_made.push(...now.runs_made ?? [])
    warnings.push(...now.warnings ?? [])
  }
  return { runs_made, entries, bytes, warnings }
}
