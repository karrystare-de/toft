import type { Place } from '../../drafts'
import { bare } from './words'

/** Where a table's note is typed; null for one of personal's in a tenant, which is read there only. */
export const noteOf = (level: string, table: string): Place | null =>
  (level !== 'personal' && table.startsWith('personal:') ? null : { level, save: 'dataset.annotate', of: bare(table), name: `the note of ${table}` })
