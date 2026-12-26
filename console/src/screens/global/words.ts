// How the numbers of a level are said.
import { startedAt } from '../../time'
import { heldBy, isUnread } from './numbers'
import type { Held, Kind, Numbers } from './shapes'

export const COMING = '…'
export const number = (n: number): string => n.toLocaleString('en')
const PARTS: [kind: Kind, one: string, many: string][] = [
  ['profiles', 'profile', 'profiles'], ['documents', 'document', 'documents'], ['tasks', 'task', 'tasks'],
  ['projects', 'project', 'projects'], ['lake_tables', 'lake table', 'lake tables'], ['queries', 'query', 'queries'],
  ['pipelines', 'pipeline', 'pipelines'], ['lookups', 'dictionary', 'dictionaries'], ['runtimes', 'runtime', 'runtimes'],
  ['entries', 'schedule entry', 'schedule entries'],
]
const many = (n: number, one: string, more: string): string => `${number(n)} ${n === 1 ? one : more}`

/** When something was last done in the level: a moment, `not yet`, `not known`, or … while it is
 * on its way. */
export function lastActive(numbers: Numbers | null, name: string): string {
  const level = heldBy(numbers, name)
  if (!numbers || !level) return COMING
  if (level.last_active) return startedAt(level.last_active)
  return isUnread(numbers.unread, name, 'runs') ? 'not known' : 'not yet'
}

/** What the level holds: `3.0 MiB in 3 scopes, 1 profile, 2 tasks`; what there is none of is not
 * named. */
export function holds(numbers: Numbers | null, name: string): string {
  const level = heldBy(numbers, name)
  if (!numbers || !level) return COMING
  const parts = PARTS.flatMap(([kind, one, more]) => (level[kind] ? [many(level[kind], one, more)] : []))
  const all = [...inScopes(level), ...parts].join(', ')
  if (isUnread(numbers.unread, name)) return all ? `${all}, and what can’t be read now` : 'not known: it can’t be read now'
  return all || 'nothing yet'
}
function inScopes(level: Held): string[] {
  if (!level.scopes) return []
  const [size, said] = [sizeOf(level), many(level.scopes, 'scope', 'scopes')]
  return [size ? `${size} in ${said}` : said]
}
/** What its files take: `at least` where some could not be counted; '' while it is not known. */
export const sizeOf = ({ size, unread_folders: left }: Held): string => (size ? `${left ? 'at least ' : ''}${size}` : '')
