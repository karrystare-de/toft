// Where an artifact opens: on the page made for its type, or on its own.
import { pageIn } from '../../levels'

const PAGES: Record<string, string> = { document: 'documents', task: 'tasks', lake_table: 'lakes' }
export interface Opened { id: string; type: string | null; name: string | null; status?: string }
/** Whether a page is made for an artifact of this type. A lake's table opens by its name, and has
 * none once it is dropped: its artifact is archived then. */
export const hasPage = ({ type, name, status }: Opened): boolean =>
  !!type && Object.hasOwn(PAGES, type) && (type !== 'lake_table' || (!!name && status !== 'archived'))
export function openIn(level: string | null, of: Opened): string {
  if (!hasPage(of)) return pageIn(level, 'artifacts', of.id)
  return pageIn(level, PAGES[of.type ?? ''] ?? '', of.type === 'lake_table' ? tableOf(of) : of.id)
}
/** Its name as the level says it: personal's have `personal:` before theirs, as their ids do. */
function tableOf({ id, name }: Opened): string {
  const bare = (name ?? '').replace(/^personal:/, '')
  return id.startsWith('personal:') ? `personal:${bare}` : bare
}
