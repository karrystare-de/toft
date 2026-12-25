// Where an artifact opens: on the page made for its type, or on its own.
import { pageIn } from '../../levels'
import type { Link } from './shapes'

const PAGES: Record<string, string> = { document: 'documents', task: 'tasks', initiative: 'initiatives', lake_table: 'lakes', library_file: 'library', pipeline: 'pipelines', project: 'projects', runtime: 'runtimes' }
/** Those that open by their name, not by their id, and in which status nothing opens by it any more:
 * a table that was dropped is archived. */
const BY_NAME: Record<string, readonly string[]> = { lake_table: ['archived'], pipeline: ['archived', 'superseded'], project: ['archived', 'superseded'], runtime: ['archived', 'superseded'] }
/** Those that only the level they are of shows: personal's open there, from a tenant's page too. */
const AT_THEIR_LEVEL: readonly string[] = ['project', 'runtime']
export interface Opened { id: string; type: string | null; name: string | null; status?: string }
const goneWhen = (type: string | null): readonly string[] | undefined => (type && Object.hasOwn(BY_NAME, type) ? BY_NAME[type] : undefined)
/** Whether an artifact has a page made for its type. */
export const hasPage = ({ type, name, status }: Opened): boolean =>
  !!type && Object.hasOwn(PAGES, type) && (!goneWhen(type) || (!!name && !goneWhen(type)?.includes(status ?? '')))
export function openIn(level: string | null, of: Opened): string {
  if (!hasPage(of)) return pageIn(level, 'artifacts', of.id)
  const page = PAGES[of.type ?? ''] ?? ''
  if (AT_THEIR_LEVEL.includes(of.type ?? '') && of.id.startsWith('personal:')) return pageIn('personal', page, bare(of))
  return pageIn(level, page, goneWhen(of.type) ? nameOf(of) : of.id)
}
/** Its name as the level says it: personal's have `personal:` before theirs, as their ids do. */
const nameOf = (of: Opened): string => (of.id.startsWith('personal:') ? `personal:${bare(of)}` : bare(of))
const bare = ({ name }: Opened): string => (name ?? '').replace(/^personal:/, '')
/** Where the other end of a link opens: a run on screen 28, an artifact on its page. */
export const endOf = (level: string, { id, end_type, name, status }: Link): string =>
  (id.startsWith('run:') ? pageIn(level, 'runs', id.slice(4)) : openIn(level, { id, type: end_type, name, status }))
