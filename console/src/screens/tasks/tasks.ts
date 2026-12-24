// What the console says of tasks (src/toft/console/screens/tasks.py), and how the page groups,
// filters and says them: it holds every task there is to do, so none of it asks the server.
import { daysTo, monday, monthDay, near, plus } from '../../days'
import { labelOf, notActive } from '../../levels'
import { visible } from '../../text'
import { midnight } from '../../time'
import type { Link } from '../artifacts/shapes'

export const STATUSES = ['open', 'in_progress', 'waiting', 'done', 'dropped'] as const
export type Status = (typeof STATUSES)[number]
export const NAMES: Record<Status, string> = {
  open: 'Open', in_progress: 'In progress', waiting: 'Waiting', done: 'Done', dropped: 'Dropped',
}
/** The status inside a sentence. */
export const lower = (status: Status): string => NAMES[status].toLowerCase()
export const PRIORITIES = ['high', 'normal', 'low'] as const
export type Priority = (typeof PRIORITIES)[number]

interface Known {
  id: string
  title: string
  status: Status
  due: string | null
  priority: Priority
  /** Its rule in words: `every Mon`. */
  repeats: string | null
}
export interface Task extends Known {
  late: boolean
  waiting_for: string | null
  subtasks: number
  subtasks_done: number
  /** The title of the task it is part of. */
  part_of: string | null
  parent_id: string | null
  /** The names of the initiatives it belongs to, and their ids. */
  initiatives: string[]
  initiative_ids: string[]
  tags: string[]
  closed_at: string | null
  level: string
  read_only: boolean
}
export type Counts = Record<Status | 'late' | 'today', number>
/** `counts`: of all there are, by level, but for subtasks. `total`: how many match, shown or not. */
export interface Found { tasks: Task[]; total: number; counts: Record<string, Counts> }

type Other = Pick<Known, 'id' | 'title' | 'due' | 'status'>
/** One task, as its page shows it. */
export interface Whole extends Known {
  late: boolean
  repeat: string | null
  /** The next days its rule falls on. */
  coming: string[]
  waiting_for: string | null
  part_of: { id: string; title: string } | null
  subtasks: Known[]
  previous: Other | null
  next: Other | null
  links: Link[]
  tags: string[]
  closed_at: string | null
  archived: boolean
  level: string
  read_only: boolean
  created_at: string
  updated_at: string
  description: string
}
/** What a change of status says, and what a dry run says it would. */
export interface StatusSet {
  status: Status
  changed: number
  unchanged: number
  made: number
  tasks: {
    id: string; title: string; was: Status; status: Status; changes: boolean
    next_id: string | null; next_due: string | null; subtasks_open: number
  }[]
  undo?: string | null
}
export interface Updated { title: string; due: string | null; repeats: string | null; undo?: string | null }

export const many = (n: number, one: string, more = `${one}s`): string => `${n.toLocaleString('en')} ${n === 1 ? one : more}`
/** Whether it is one of personal's, read from a tenant: its id says so. That it is `read_only` does
 * not: so is each of an archived tenant's own. */
export const isPersonals = ({ id }: { id: string }): boolean => id.startsWith('personal:')
/** Its title without the level that a tenant sees before one of personal's: a dot and a lock say it. */
export const titleOf = ({ id, title }: { id: string; title: string }): string =>
  visible(isPersonals({ id }) ? title.replace(/^personal:/, '') : title)
export const partOf = ({ parent_id, part_of }: Pick<Task, 'parent_id' | 'part_of'>): string =>
  (part_of ? `part of ${titleOf({ id: parent_id ?? '', title: part_of })}` : '')
/** The initiatives it belongs to, by id, each with its name. */
export const initiativesOf = ({ initiatives, initiative_ids: ids }: Pick<Task, 'initiatives' | 'initiative_ids'>): [string, string][] =>
  ids.map((id, at) => [id, titleOf({ id, title: initiatives[at] ?? '' })])
export const inInitiatives = (task: Task): string => initiativesOf(task).map(([, name]) => name).join(', ')
/** Why nothing of it can be changed at `level`; null while it can. */
export function fixedAt(level: string, task: { id: string; read_only: boolean; archived?: boolean }): string | null {
  const name = visible(labelOf(level))
  if (isPersonals(task)) return `Personal’s is read-only in ${name}: open it in Personal`
  if (task.archived && !task.read_only) return 'It is archived: make it active again in Artifacts first'
  return notActive(level) ?? (task.read_only ? `${name} takes no changes now` : null)
}
export const isClosed = ({ status }: { status: Status }): boolean => status === 'done' || status === 'dropped'

type Dated = { status: Status; due: string | null }
export type Kind = '' | 'none' | 'late' | 'today' | 'week' | 'later'
/** When it is due, of one that is to do; '' for one that is over. */
export function kindOf(task: Dated, today: string): Kind {
  if (isClosed(task)) return ''
  if (!task.due) return 'none'
  if (task.due <= today) return task.due < today ? 'late' : 'today'
  return task.due <= plus(monday(today), 6) ? 'week' : 'later'
}
export function dueText(task: Dated, today: string): string {
  if (!task.due) return 'no date'
  return kindOf(task, today) === 'late' ? `${many(daysTo(task.due, today), 'day')} late` : near(task.due, today)
}

const DUES: Record<string, Kind[]> = { late: ['late'], today: ['today'], week: ['today', 'week'], none: ['none'] }
export const DUE_NAMES: [string, string][] = [['', 'All'], ['late', 'Late'], ['today', 'Today'], ['week', 'This week'], ['none', 'No date']]
/** Whether a filter by due day takes it. Without one, a subtask shows on its task's page alone. */
export const isDue = (task: Task, due: string, today: string): boolean =>
  (due ? (DUES[due] ?? []).includes(kindOf(task, today)) : !task.parent_id)

/** What is to do first: the late, then by day, those of no day last; then what was closed, the last first. */
export function inOrder(a: Task, b: Task): number {
  const [over, other] = [isClosed(a), isClosed(b)]
  if (over !== other) return over ? 1 : -1
  if (over) return (b.closed_at ?? '').localeCompare(a.closed_at ?? '')
  return (a.due ?? '9').localeCompare(b.due ?? '9') || PRIORITIES.indexOf(a.priority) - PRIORITIES.indexOf(b.priority)
}
const LATELY = 7 // days
/** Whether it was closed in the last seven days: the board shows no older one unasked. */
export const isLately = ({ closed_at }: Task, now = new Date()): boolean =>
  !closed_at || now.getTime() - Date.parse(closed_at) <= LATELY * 86_400_000

const quoted = (title: string) => `“${visible(title.replace(/^personal:/, ''))}”`
/** What a change of status came to: what it made, and what it left open. */
export function saidOfStatus({ status, made, tasks }: StatusSet, today: string): string {
  const changed = tasks.filter((task) => task.changes)
  const [task] = changed
  if (!task) return ''
  const by = '(work.set_status).'
  if (changed.length > 1) {
    const next = made ? ` ${made} of them ${made === 1 ? 'repeats: its next one is' : 'repeat: their next ones are'} made` : ''
    return `${many(changed.length, 'task is', 'tasks are')} ${lower(status)}${next ? `.${next}` : ''} ${by}`
  }
  const next = task.next_due ? `. The next one is due ${near(task.next_due, today)}` : ''
  const left = task.subtasks_open ? `. ${many(task.subtasks_open, 'subtask is', 'subtasks are')} still open` : ''
  return `${quoted(task.title)} is ${lower(status)}${next}${left} ${by}`
}
export const saidOfNew = ({ title, due }: Pick<Updated, 'title' | 'due'>, today: string): string =>
  `Added ${quoted(title)}${due ? `, due ${near(due, today)}` : ''} (work.create).`
/** What a change of one task came to, by what was asked for. */
export function saidOfUpdate(asked: Partial<Record<string, string>>, { title, due, repeats }: Updated, today: string): string {
  const by = '(work.update).'
  const [what = ''] = Object.keys(asked)
  const said: Record<string, () => string> = {
    title: () => `Renamed to ${quoted(title)}`,
    description: () => 'Saved the description',
    priority: () => `Its priority is ${asked.priority}`,
    due: () => (due ? `${quoted(title)} is due ${near(due, today)}` : `${quoted(title)} has no due date now`),
    repeat: () => (repeats ? `It repeats ${repeats}` : 'It no longer repeats'),
    waiting_for: () => (asked.waiting_for ? `Waiting for ${visible(asked.waiting_for)}` : 'It no longer says what it waits for'),
  }
  return `${said[what]?.() ?? `Changed ${quoted(title)}`} ${by}`
}

/** When it was closed: `today`, `Fri 18 Dec`. A moment is the server's, in UTC; its day the reader's. */
export function closedDay({ closed_at }: { closed_at: string | null }, today: string): string {
  return closed_at ? near(midnight(new Date(closed_at)), today) : ''
}

/** A repeat rule's parts, as the server writes it: `FREQ=WEEKLY;BYDAY=MO,TH;COUNT=6`. */
export const partsOf = (rule: string | null): Record<string, string> =>
  Object.fromEntries((rule ?? '').split(';').filter(Boolean).map((part) => part.split('=') as [string, string]))
export const ruleOf = (parts: Record<string, string | undefined>): string =>
  Object.entries(parts).filter(([, value]) => value).map(([name, value]) => `${name}=${value}`).join(';')
/** `20270331`, as a rule has its last day, as a day. */
export const untilDay = (text: string, today: string): string =>
  monthDay(`${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`, today)
