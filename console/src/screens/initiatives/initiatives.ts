// What the console says of initiatives (src/toft/console/screens/initiatives.py), and how the page
// groups and says them: it holds every one that is not put away, so none of it asks the server.
import { monthDay } from '../../days'
import { labelOf, notActive } from '../../levels'
import { visible } from '../../text'
import { isPersonals, many, type Priority, type Status as TaskStatus } from '../tasks/tasks'

export const STATUSES = ['active', 'paused', 'done', 'dropped'] as const
export type Status = (typeof STATUSES)[number]
export const NAMES: Record<Status, string> = { active: 'Active', paused: 'Paused', done: 'Done', dropped: 'Dropped' }
/** What is said beside those of a status. */
export const NOTES: Record<Status, string> = {
  active: '', paused: 'nothing is expected of you', done: 'archive one to take it off this list', dropped: '',
}

interface Known {
  id: string
  name: string
  goal: string
  status: Status
  start: string | null
  end: string | null
  /** When it was set done or dropped. */
  closed_at: string | null
  archived: boolean
  /** When it moved last, what that was, and how many of the owner's days ago; `quiet`: too long. */
  moved_at: string
  moved: string
  quiet_days: number
  quiet: boolean
  tasks_open: number
  tasks_waiting: number
  tasks_late: number
  level: string
  read_only: boolean
}
/** An initiative in the list, with what comes next in it. */
export interface Line extends Known {
  next: string | null
  next_id: string | null
  next_status: TaskStatus | null
  next_due: string | null
  next_late: boolean
  waiting_for: string | null
  /** How many things belong to it. */
  things: number
}
export type Counts = Record<Status | 'archived', number>
/** `counts`: of the level and personal together, archived ones apart. */
export interface Found { initiatives: Line[]; total: number; counts: Counts }

export interface TaskLine {
  id: string
  title: string
  status: TaskStatus
  due: string | null
  late: boolean
  priority: Priority
  waiting_for: string | null
  subtasks: number
  subtasks_done: number
  closed_at: string | null
}
export interface Thing {
  id: string
  type: string
  /** A document's: `decision`, `note`. */
  kind: string | null
  name: string
  status: string
  stage: string | null
}
export interface LinkedRun { run_id: string; operation: string | null; about: string | null; status: string; started_at: string | null }
export interface Move { at: string; what: string; run_id: string | null }
/** One initiative, as its page shows it. */
export interface Whole extends Known {
  tags: string[]
  created_at: string
  updated_at: string
  /** Links of it that make nothing belong to it. */
  linked_otherwise: number
  tasks: TaskLine[]
  things: Thing[]
  runs: LinkedRun[]
  moves: Move[]
}
/** What a change of its status says; a warning beside it says how many tasks stay open. */
export interface StatusSet { name: string; status: Status; undo?: string | null }
/** What a change of what belongs to it says, for each thing that was named. */
export interface Linked {
  id: string
  name: string
  changed: number
  things: { id: string; type: string; name: string; changes: boolean; note: string | null }[]
  undo?: string | null
}
/** An initiative that a thing belongs to. */
export interface In { id: string; name: string; link_id: string }

const bare = (name: string) => name.replace(/^personal:/, '')
/** Its name without the level that a tenant sees before one of personal's: a dot and a lock say it. */
export const nameOf = ({ id, name }: { id: string; name: string }): string => visible(isPersonals({ id }) ? bare(name) : name)
export const quoted = (name: string): string => `“${visible(bare(name))}”`
/** `A, B and C`. */
export const listed = (names: string[]): string => [names.slice(0, -1).join(', '), ...names.slice(-1)].filter(Boolean).join(' and ')
export const isEnded = ({ status }: { status: Status }): boolean => status === 'done' || status === 'dropped'

/** Why nothing of it can be changed at `level`; null while it can. */
export function fixedAt(level: string, one: { id: string; read_only: boolean; archived: boolean }): string | null {
  const name = visible(labelOf(level))
  if (isPersonals(one)) return `Personal’s is read-only in ${name}: open it in Personal`
  if (one.archived && !one.read_only) return 'It is archived: bring it back first'
  return notActive(level) ?? (one.read_only ? `${name} takes no changes now` : null)
}

/** When it moved last, in the owner's days, as the server counts them. */
export const movedWhen = ({ quiet_days: days }: { quiet_days: number }): string =>
  (days === 0 ? 'Today' : days === 1 ? 'Yesterday' : `${days} days ago`)
/** The same beside a list of its moves. */
export function lastMoved(one: Known): string {
  if (isEnded(one)) return ''
  if (one.quiet) return `nothing for ${many(one.quiet_days, 'day')}`
  return `last ${movedWhen(one).toLowerCase()}`
}
/** `3 open tasks, 1 waiting`. */
export const tally = ({ tasks_open: open, tasks_waiting: waiting }: Known): string =>
  `${many(open, 'open task')}${waiting ? `, ${waiting} waiting` : ''}`
/** Its days in words: `Since 1 Dec, no end set`. */
export function days({ start, end }: { start: string | null; end: string | null }, today: string): string {
  const [from, to] = [start && monthDay(start, today), end && monthDay(end, today)]
  if (from && to) return `${from} to ${to}`
  if (from) return `${(start ?? '') > today ? 'From' : 'Since'} ${from}, no end set`
  return to ? `Until ${to}` : 'No days set'
}

export const saidOfStatus = ({ name, status }: StatusSet): string => `${quoted(name)} is ${status} (work.initiative_set_status).`
/** What linking came to: what belongs to it now, and what it was sorted out of. */
export function saidOfLink({ name, things }: Linked): string {
  const [first, ...more] = things
  const what = first ? `${quoted(first.name)}${more.length ? ` and ${more.length} more` : ''}` : 'It'
  const notes = first?.note && first.changes && !more.length ? `: ${visible(first.note)}` : ''
  return `${what} ${more.length ? 'belong' : 'belongs'} to ${quoted(name)} now${notes} (work.initiative_link).`
}
export const saidOfUnlink = ({ name, things }: Linked): string =>
  `${things[0] ? quoted(things[0].name) : 'It'} no longer belongs to ${quoted(name)} (work.initiative_unlink).`

/** What belongs to an initiative but its tasks and runs, by what it is. */
const KINDS: [string, (thing: Thing) => boolean][] = [
  ['Designs', ({ type, kind }) => type === 'document' && kind === 'design'],
  ['Documents', ({ type }) => type === 'document'],
  ['Projects', ({ type }) => type === 'project'],
  ['Lake tables', ({ type }) => type === 'lake_table'],
  ['Pipelines and queries', ({ type }) => type === 'pipeline' || type === 'query'],
  ['Other', () => true],
]
export interface Gathered { name: string; things: Thing[] }
export function byKind(things: Thing[]): Gathered[] {
  const groups = KINDS.map(([name]): Gathered => ({ name, things: [] }))
  for (const thing of things) groups[KINDS.findIndex(([, takes]) => takes(thing))]?.things.push(thing)
  return groups.filter((group) => group.things.length)
}
/** What is said beside a thing: what it is, when its group does not say it, and its state. */
export function aboutThing({ type, kind, status, stage }: Thing): string {
  const what = type === 'document' ? (kind === 'design' ? '' : kind) : ['project', 'lake_table'].includes(type) ? '' : type.replaceAll('_', ' ')
  return [what, status === 'active' ? stage : status].filter(Boolean).map((said) => visible(String(said).replaceAll('_', ' '))).join(' · ')
}
