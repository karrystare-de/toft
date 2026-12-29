// What the console says of tasks (src/toft/console/screens/tasks.py), and how the page groups,
// filters and says them: it holds every task there is to do, so none of it asks the server.
import { meanwhile } from '../../changes'
import { daysTo, monday, monthDay, near, plus } from '../../days'
import { labelOf, notActive } from '../../levels'
import { many, number, visible } from '../../text'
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
  /** It grows with each change of the task: what the page saw of it. */
  edit: number
  level: string
  read_only: boolean
  /** It waits in the Inbox: Tasks itself says so. */
  unsorted?: boolean
}
export type Counts = Record<Status | 'late' | 'today' | 'to_chase', number>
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
  unsorted: boolean
  created_at: string
  updated_at: string
  description: string
}
export type Sub = Whole['subtasks'][number]
/** What a change to many says, and what a dry run says it would. */
interface ManySet<Line> {
  changed: number
  unchanged: number
  /** How many it leaves as they are; `why` says so of each. */
  left: number
  tasks: (Line & { id: string; title: string | null; changes: boolean; why: string | null })[]
  undo?: string | null
}
export interface StatusSet extends ManySet<{ was: Status; status: Status; next_id: string | null; next_due: string | null; subtasks_open: number }> {
  status: Status
  made: number
}
/** `due`: the day that was asked for; a task that repeats goes to its rule's first one from then on. */
export interface DueSet extends ManySet<{ was: string | null; due: string | null; repeats: string | null }> { due: string | null }
export interface PrioritySet extends ManySet<{ was: Priority; priority: Priority }> { priority: Priority }
export type AnySet = StatusSet | DueSet | PrioritySet
/** What many tasks can be given at once, as the server calls it. */
export type What = 'status' | 'due' | 'priority'
/** The tasks a change is for, as the reader saw each (its `edit`). */
export type Seen = Record<string, number>

/** What is read off the end of a line, as it was typed (`words`), and what it says: a day as
 * `2026-12-25`. */
export interface Read { what: 'day' | 'priority' | 'tag'; words: string; value: string }
/** `read_on`: the day it was read on, which `fri` or `tomorrow` is counted from. */
export interface LineRead { title: string; read: Read[]; read_on: string }
/** A line that adds a task. `keep`: words at its end that belong to the title. `read_on`: the day
 * the reading that showed was of, so that the same is saved; none when nothing showed. */
export interface Typed { line: string; keep: string[]; read_on?: string }
export interface Added { title: string; read: Read[]; undo?: string | null }
export interface Updated {
  title: string; due: string | null; repeats: string | null; undo?: string | null
  /** What was there before, of what was asked for. */
  was?: { title?: string; due?: string | null; waiting_for?: string | null }
}

export const MOST = 500 // tasks that one change takes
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
export type Kind = '' | 'none' | 'late' | 'chase' | 'today' | 'week' | 'later'
/** When it is due, of one that is to do; '' for one that is over. One whose day has passed is late, and to
 * chase when it waits for somebody. The server says so too (`late` and `to_chase`, by
 * plugins/work/src/toft_work/lateness.py): the page says it by its own day, which is new at midnight. */
export function kindOf(task: Dated, today: string): Kind {
  if (isClosed(task)) return ''
  if (!task.due) return 'none'
  if (task.due < today) return task.status === 'waiting' ? 'chase' : 'late'
  if (task.due === today) return 'today'
  return task.due <= plus(monday(today), 6) ? 'week' : 'later'
}
export function dueText(task: Dated, today: string): string {
  if (!task.due) return 'no date'
  const kind = kindOf(task, today)
  if (kind === 'chase') return `to chase since ${near(task.due, today)}`
  return kind === 'late' ? `${many(daysTo(task.due, today), 'day')} late` : near(task.due, today)
}
/** The same among other words: `due tomorrow`, `to chase since yesterday`. */
export const dueWords = (task: Dated, today: string): string =>
  (kindOf(task, today) === 'chase' ? '' : 'due ') + dueText(task, today)

/** What to do about a task that waits for somebody, once its day has come: `Chase: the DBA team`. '' for
 * every other task. */
export const chase = (task: Pick<Task, 'status' | 'due' | 'waiting_for'>, today: string): string =>
  (task.status === 'waiting' && !!task.due && task.due <= today ? (task.waiting_for ? `Chase: ${visible(task.waiting_for)}` : 'Chase it') : '')

const DUES: Record<string, Kind[]> = { late: ['late'], today: ['today'], week: ['today', 'week'], none: ['none'] }
export const DUE_NAMES: [string, string][] = [['', 'All'], ['late', 'Late'], ['today', 'Today'], ['week', 'This week'], ['none', 'No date']]
/** Whether a filter by due day takes it. Without one, a subtask shows on its task's page alone. One that is
 * to chase today is not due today: Next and `work.counts` say so too. */
export const isDue = (task: Task, due: string, today: string): boolean =>
  (due ? (DUES[due] ?? []).includes(kindOf(task, today)) && !(due === 'today' && task.status === 'waiting') : !task.parent_id)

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

/** What one thing that was read off a line comes to. */
export function saidOfRead({ what, value }: Read, today: string): string {
  if (what === 'day') return `Due ${near(value, today)}`
  return what === 'tag' ? `#${value}` : `${value[0]?.toUpperCase()}${value.slice(1)} priority`
}

const quoted = (title: string) => `“${visible(title.replace(/^personal:/, ''))}”`
/** What a change of status came to: what it made, and what it left open. */
export function saidOfStatus({ status, made, tasks }: StatusSet, today: string): string {
  const changed = tasks.filter((task) => task.changes)
  const [task] = changed
  if (!task) return NONE_CHANGED
  const by = '(work.set_status).'
  if (changed.length > 1) {
    const next = made ? ` ${made} of them ${made === 1 ? 'repeats: its next one is' : 'repeat: their next ones are'} made` : ''
    return `${many(changed.length, 'task is', 'tasks are')} ${lower(status)}${next ? `.${next}` : ''} ${by}`
  }
  const next = task.next_due ? `. The next one is due ${near(task.next_due, today)}` : ''
  const left = task.subtasks_open ? `. ${many(task.subtasks_open, 'subtask is', 'subtasks are')} still open` : ''
  return `${quoted(task.title ?? '')} is ${lower(status)}${next}${left} ${by}`
}
/** What a day or a priority for many came to; a task that repeats may have got another day. */
function saidOfDue({ due, tasks }: DueSet, today: string): string {
  const changed = tasks.filter((task) => task.changes)
  const same = changed.filter((task) => task.due === due)
  const by = '(work.set_due).'
  const [one] = changed
  if (!one) return NONE_CHANGED
  if (changed.length === 1) {
    const rule = same.length ? '' : `, as it repeats ${one.repeats}`
    return `${quoted(one.title ?? '')} ${one.due ? `is due ${near(one.due, today)}${rule}` : 'has no due date now'} ${by}`
  }
  if (!due) return `${many(changed.length, 'task')} have no due date now ${by}`
  const others = changed.length - same.length
  const theirs = others ? `${many(others, 'repeating task is', 'repeating tasks are')} on the next day of ${others === 1 ? 'its' : 'their'} rule` : ''
  const those = same.length ? `${many(same.length, 'task is', 'tasks are')} due ${near(due, today)}` : ''
  return `${[those, theirs].filter(Boolean).join(', and ')} ${by}`
}
function saidOfPriority({ priority, tasks }: PrioritySet): string {
  const changed = tasks.filter((task) => task.changes)
  const [one] = changed
  if (!one) return NONE_CHANGED
  return `${changed.length === 1 ? `The priority of ${quoted(one.title ?? '')} is` : `${many(changed.length, 'task')} have the priority`} ${priority} (work.set_priority).`
}
const NONE_CHANGED = 'Nothing changed.'
const NAMED = 3 // of those that were left, in a notice
/** Which ones a change to many left as they are, after what it did: the server says only how many. */
function withLeft(said: string, { tasks }: AnySet): string {
  const left = tasks.filter((task) => task.why)
  if (!left.length) return said
  const names = left.slice(0, NAMED).map((task) => (task.title ? quoted(task.title) : 'one that is gone'))
  const more = left.length - names.length
  return `${said} Left as ${left.length === 1 ? 'it is' : 'they are'}: ${names.join(', ')}${more ? ` and ${number(more)} more` : ''}.`
}
/** What a change to many came to, with those it left. */
export function saidOfMany(answer: AnySet, today: string): string {
  if ('due' in answer) return withLeft(saidOfDue(answer, today), answer)
  return withLeft('priority' in answer ? saidOfPriority(answer) : saidOfStatus(answer, today), answer)
}
/** What a change does to one of its tasks, in the list of a dry run. */
export function saidOfOne(one: AnySet['tasks'][number], today: string): string {
  if (one.why) return `stays: ${one.why}`
  if ('status' in one) {
    if (!one.changes) return `stays: it is ${lower(one.status)} already`
    return `${lower(one.was)} → ${lower(one.status)}${one.next_due ? `, and makes the next one, due ${near(one.next_due, today)}` : ''}`
  }
  if ('priority' in one) return one.changes ? `${one.was} → ${one.priority}` : `stays: it is ${one.priority} already`
  const day = (due: string | null) => (due ? near(due, today) : 'no date')
  if (!one.changes) return `stays: ${one.due ? `it is due ${day(one.due)}` : 'it has no date'} already`
  return `${day(one.was)} → ${day(one.due)}${one.due && one.repeats ? `, as it repeats ${one.repeats}` : ''}`
}
export const saidOfNew = ({ title, due }: Pick<Updated, 'title' | 'due'>, today: string): string =>
  `Added ${quoted(title)}${due ? `, due ${near(due, today)}` : ''} (work.create).`
/** The same of one that was typed as a line, with each word that was taken out of its title: Enter
 * may come before a chip showed it. */
export function saidOfAdded({ title, read }: Added, today: string): string {
  const said = read.map((one) => {
    const is = one.what === 'day' ? `due ${near(one.value, today)}` : one.what === 'tag' ? `#${one.value}` : `${one.value} priority`
    return is === one.words ? is : `${is} (${quoted(one.words)})`
  })
  return `Added ${[quoted(title), ...said].join(', ')} (work.add).`
}
/** What a change of one task came to, by what was asked for. `began`: what its field showed as its reader began
 * to type. */
export function saidOfUpdate(asked: Partial<Record<string, string>>, { title, due, repeats, was }: Updated, today: string, began?: string): string {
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
  const day = was?.due ? monthDay(was.due, today) : ''
  const before: Record<string, () => string> = {
    title: () => meanwhile(was?.title ?? '', began, `it was ${quoted(was?.title ?? '')}`),
    due: () => meanwhile(day, began, day ? `it was due ${day}` : 'it had no due date'),
    waiting_for: () => meanwhile(was?.waiting_for ?? '', began, was?.waiting_for ? `it waited for ${visible(was.waiting_for)}` : 'it said nothing'),
  }
  return `${said[what]?.() ?? `Changed ${quoted(title)}`} ${by}${(was && before[what]?.()) ?? ''}`
}

/** A repeat rule's parts, as the server writes it: `FREQ=WEEKLY;BYDAY=MO,TH;COUNT=6`. */
export const partsOf = (rule: string | null): Record<string, string> =>
  Object.fromEntries((rule ?? '').split(';').filter(Boolean).map((part) => part.split('=') as [string, string]))
export const ruleOf = (parts: Record<string, string | undefined>): string =>
  Object.entries(parts).filter(([, value]) => value).map(([name, value]) => `${name}=${value}`).join(';')
/** `20270331`, as a rule has its last day, as a day. */
export const untilDay = (text: string, today: string): string =>
  monthDay(`${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`, today)
