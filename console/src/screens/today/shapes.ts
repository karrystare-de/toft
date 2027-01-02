// What the console says of a day (src/toft/console/screens/today.py), a part at a time.
import type { RunRow } from '../runs/shapes'
import type { Entry as OnADay } from '../schedule/shapes'
import type { Status, Task } from '../tasks/tasks'

/** An entry of the schedule. `when`: on that day, `14:30-15:15`, `until 10:00`, `all day`. `state`: null for
 * what comes after the next, and for whole days. */
export interface Scheduled extends OnADay { when: string; state: 'over' | 'on now' | 'next' | null }
/** `now`: the moment of the answer, by this computer's clock. */
export interface Schedule { entries: Scheduled[]; total: number; now: string; hint?: string }

/** How the pipeline or the preset that a task links to ran last here. */
export interface About {
  type: 'pipeline' | 'preset'
  id: string
  name: string
  /** Whether that could be read; without it nothing is said of its last run. */
  known: boolean
  last_status: string | null
  last_run: string | null
  last_at: string | null
}
/** `note`: whom to chase. `runs`: null when it is not known what it links to. */
export interface DueTask extends Task { note: string | null; runs: About[] | null }
/** `total`: how many there are, shown or not. `late`: of those to do. `to_chase`: that wait for somebody,
 * with their day come or passed. */
export interface Tasks { due: DueTask[]; total: number; late: number; to_chase: number; hint?: string }

/** A piece of a line's words, and what it links to. */
export interface Said { text: string; to: { id: string; type: string | null; kind: string | null; name: string | null; status: string } | null }
export interface PlanLine {
  line: number
  /** Tells how the line was, so that a tick is of no other one. */
  key: string
  ticked: boolean
  deep: number
  says: Said[]
  /** It says more than its first words. */
  more: boolean
  /** How many tasks it links to. */
  links: number
  /** How many open tasks have the title that it links to, when it may mean any of them; else 0. */
  alike: number
  /** The tasks it is about, as they are now, and at most three of those `alike`; null when that is not
   * known. A link of its words to one leads to that one. */
  tasks: (Task & { status: Status })[] | null
  /** The one task that a tick of it marks done. */
  closes: string | null
}
export interface Entry { line: number; at: string | null; says: Said[]; more: boolean }
export interface Log {
  id: string | null
  title: string | null
  status: string | null
  restore_by: string | null
  read_only: boolean
  edit: number | null
  has_plan: boolean
  plan: PlanLine[]
  /** How many lines of the plan come after those. */
  plan_after: number
  plan_says_more: boolean
  unticked: number
  /** Unticked lines in other parts of the log. */
  unticked_elsewhere: number
  entries: Entry[]
  log_before: number
  /** The day of the last log, and how many of its lines are not ticked. */
  offer: { day: string; lines: number } | null
  hint?: string
}

export interface Going extends RunRow { /** null: not known. */ can_cancel: boolean | null; progress: Record<string, unknown> | null; usually_takes: string | null }
export interface Running { runs: Going[]; total: number; hint?: string }
/** `older`: it ended before the last three days, and shows until it was seen. `ran_well_run`: the run of the same call that went well
 * since, and when; only those of `mended_runs` have them. */
export interface Failed extends Omit<RunRow, 'parent' | 'parent_operation'> {
  ended_at: string | null; older: boolean; /** It was to tell only what it would do. */ dry_run: boolean
  ran_well_run?: string; ran_well_at?: string
}
export interface Failures {
  runs: Failed[]
  /** How many there are to look at: none that ran well since. */
  total: number
  /** Every failure since then shows. */
  since: string
  /** When the day was looked at last, when that is longer ago. The page asks with it as long as it is open. */
  back_to: string | null
  /** How many of them ended before the last three days. */
  older: number
  /** How many failed and ran well since, and the last of them; left out when there are none. */
  mended?: number
  mended_runs?: Failed[]
  /** Calls that were refused as they were typed, which are no failures; left out when there are none. */
  refused?: number
  hint?: string
}
export interface Waiting { total: number; captures: { id: string; type: string; name: string; kind: string; captured: string }[]; hint?: string }
export interface Behind {
  id: string
  name: string
  rev: number
  last_run: string | null
  last_status: string | null
  last_started: string | null
  /** Why it can't run now. */
  problem: string | null
  newer: { table: string; at: string | null }[]
  /** Those that write what this one reads, and are behind too: they run first. */
  after: string[]
}
export interface Pipelines { behind: Behind[]; total: number; not_known: number; hint?: string }
export interface Backup { newest: string | null; old: boolean; problems: { code: string; message: string; hint: string | null }[] }

/** The weekly review that waits to be finished: none, when `week` is null. `left`: how many entries of it are
 * to plan or to drop. */
export interface Review { week: string | null; over?: boolean; left?: number; hint?: string }
interface Told { title: string; id: string }
/** What to tell others, of a day or a week: no part of either, but asked for by itself. What got done is of the
 * days from `first` to `last`; what comes next is due by `due_by`. */
export interface Update { first: string; last: string; due_by: string; done: Told[]; in_progress: Told[]; waiting: Told[]; next: Told[]; text: string; hint?: string }

export interface Parts {
  schedule: Schedule; tasks: Tasks; log: Log; running: Running; failures: Failures; inbox: Waiting; review: Review; pipelines: Pipelines; backup: Backup
}
export type Name = keyof Parts
/** One part of the day, as the server says it. `not_here`: this toft has nothing that knows of it.
 * `not_whole`: something of it could not be read, as a warning says, so there may be more. */
export type Answer<N extends Name> = { day: string; week: number; at: string; not_here?: string[]; not_whole?: string[] } & { [name in N]?: Parts[N] }

/** One of the first things of a tenant. `command`: what makes it in a terminal, whole. */
export interface StartLine {
  line: 'profile' | 'lake' | 'personal' | 'backup'
  /** `not_known`: neither there nor missing, and `why`. */
  state: 'there' | 'missing' | 'not_known'
  command: string
  /** The first of what there is, of `total`; `type`: the first one's, of what came from Personal. */
  names: string[]
  type: string | null
  total: number
  /** What else to say of it, or why what there is does not count. */
  note: string | null
  /** What one of them still needs before it is of use, with its name. */
  lacks: string | null
  /** The lake whose folder is gone, when there is no other. */
  scope: string | null
  /** A backup's. */
  at: string | null
  size: string | null
  why: string | null
}
/** "Start here": no part of a day either, but asked for by itself. `shows`: whether something is missing. */
export interface Start { shows: boolean; there: number; total: number; lines: StartLine[]; /** It was dismissed. */ put_away: boolean; hint?: string }
/** How much of it is there, for the tenant's page, which other levels show too; empty in a toft that has no such
 * card. `not_known`: how many lines nobody can tell of now. `lacking`: how many are there and need something. */
export type StartCounts = Partial<Pick<Start, 'shows' | 'there' | 'total' | 'put_away'> & { not_known: number; lacking: number }>
export type StartAnswer = Answer<never> & { start?: Start }

/** What a tick of a line came to. */
export interface Ticked { task: string | null; next_due: string | null; subtasks_open: number; already: boolean }
/** What Global says of a level: null for what is not known. */
export interface Counts { due: number | null; late: number | null; running: number | null; failures: number | null; waiting: number | null }
