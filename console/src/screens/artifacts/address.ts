// Where an artifact opens: on the page made for its type, or on its own.
import { pageIn } from '../../levels'
import type { Link } from './shapes'

const PAGES: Record<string, string> = { document: 'documents', task: 'tasks', lake_table: 'lakes', pipeline: 'pipelines' }
const BY_NAME = ['lake_table', 'pipeline'] // these are opened by their name, not by their id
export interface Opened { id: string; type: string | null; name: string | null; status?: string }
/** Whether a page is made for an artifact of this type. A lake's table and a pipeline open by their
 * name, and have none once they are archived, as a table is that was dropped. */
export const hasPage = ({ type, name, status }: Opened): boolean =>
  !!type && Object.hasOwn(PAGES, type) && (!BY_NAME.includes(type) || (!!name && status !== 'archived'))
export function openIn(level: string | null, of: Opened): string {
  if (!hasPage(of)) return pageIn(level, 'artifacts', of.id)
  return pageIn(level, PAGES[of.type ?? ''] ?? '', BY_NAME.includes(of.type ?? '') ? nameOf(of) : of.id)
}
/** Its name as the level says it: personal's have `personal:` before theirs, as their ids do. */
function nameOf({ id, name }: Opened): string {
  const bare = (name ?? '').replace(/^personal:/, '')
  return id.startsWith('personal:') ? `personal:${bare}` : bare
}
/** Where the other end of a link opens: a run on screen 28, an artifact on its page. */
export const endOf = (level: string, { id, end_type, name, status }: Link): string =>
  (id.startsWith('run:') ? pageIn(level, 'runs', id.slice(4)) : openIn(level, { id, type: end_type, name, status }))
