import type { Place } from '../../drafts'
import type { Table } from './shapes'
import { bare } from './words'

/** Where a table's note is typed: by the table's own id, as its name may be another's later. Null for
 * one of personal's in a tenant, which is read there only. */
export const noteOf = (level: string, { table, delta_id: of }: Pick<Table, 'table' | 'delta_id'>): Place | null =>
  (level !== 'personal' && table.startsWith('personal:') ? null : {
    level, save: 'dataset.annotate', of, name: `the note of ${table}`, named: { table: bare(table) },
  })
