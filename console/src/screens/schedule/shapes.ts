// What the console says of the schedule (src/toft/console/screens/schedule.py). Every day and time is as
// this computer's clock has it, and worked out by the server: no page counts with a time zone.
import type { Link } from '../artifacts/shapes'
import type { Task } from '../tasks/tasks'

export const KINDS = ['meeting', 'time_block', 'deadline'] as const
export type Kind = (typeof KINDS)[number]

/** When something is. `until`: `00:00` for one that ends with its last day. */
export interface When {
  day: string
  at: string | null
  until: string | null
  last_day: string
  all_day: boolean
  /** Real minutes: what the clock shows differs when it changes meanwhile. 0 for a moment. */
  minutes: number | null
  length: string | null
  /** The moments it is from and to, `2026-12-24T14:30+01:00`; days, for one of whole days. */
  start: string
  end: string
  /** The time zone it goes by, when that is not this computer's, and its time there. */
  clock: string | null
  clock_at: string | null
  notes: string[]
}
interface Known extends When {
  id: string
  title: string
  kind: Kind
  /** It takes no time, as a birthday: the free hours pass over it. */
  free: boolean
  repeats: string | null
  /** It is on several days, each of which can be changed alone: it repeats, or a day that was changed
   * by itself when it did is still there. */
  series: boolean
  /** Whether this day of the series was changed by itself. */
  changed: boolean
  /** The first web address of its text. */
  join: string | null
  /** The document that has this day's meeting notes. */
  document: string | null
  /** The run that changed it last: what the page saw of it. */
  edit: string
  level: string
  read_only: boolean
}
/** An entry on a day. `on`: which day of the series it is, wherever that was moved to. */
export interface Entry extends Known { on: string }
/** The clocks go `forward` or `back` on this day, at `from`, to `until`. */
export interface ClockChange { day: string; turn: 'forward' | 'back'; from: string; until: string }
export interface Found {
  from: string
  to: string
  zone: string
  /** The moment of the answer, by this computer's clock: `2026-12-24T09:12+01:00`. */
  now: string
  entries: Entry[]
  total: number
  tasks: Task[]
  clock_changes: ClockChange[]
}
/** A day of a series that has something of its own, or was taken out. */
export interface OwnDay { on: string; day: string; what: 'changed' | 'removed'; when: string; title: string | null; in_series: boolean }
export interface Whole extends Known {
  on: string | null
  when: string
  repeat: string | null
  coming: string[]
  /** The next day of a series, for who came to it without one. */
  next: { on: string; day: string } | null
  days: OwnDay[]
  links: Link[]
  tags: string[]
  removed: boolean
  description: string
}
/** What was typed of when an entry is, as the server reads it: or what of it is `wrong`. */
export type Reading = { wrong: { param: string; message: string; hint: string | null } } | (When & {
  wrong: null
  when: string
  repeat: string | null
  repeats: string | null
  coming: string[]
  beside: { title: string; when: string; level: string }[]
  /** What stays as it is, of days that were changed by themselves. */
  stays: string[]
})
export interface Changed { id: string; title: string; kind: Kind; when: string; notes?: string[]; stays?: string[]; one_day?: boolean }
export interface Slot { day: string; at: string; until: string; length: string; minutes: number }
export interface Free { free: Slot[]; full: { day: string; why: string }[]; hours: string }
export interface Plan { free: Free; unplanned: Task[] }

interface Event { title: string; when: string | null }
export interface Brought {
  dry_run: boolean
  events: number
  new: number
  already: number
  out: number
  /** How many are left out as they are over (`since`). */
  earlier: number
  added: (Event & { kind: Kind; free: boolean; repeats: string | null; changed_days: number; notes: string[]; join: string | null; key: string; id: string | null; clock: string | null; clock_at: string | null })[]
  here: (Event & { repeats: string | null; file: string | null; id: string; removed: boolean; differs: boolean })[]
  left_out: (Event & { why: string })[]
  not_kept: string | null
  /** What the file held when it was looked at. */
  seen: string
}
/** The keys that an entry of the week has while it has the focus. */
export interface RowKeys { join: boolean; notes: boolean }
