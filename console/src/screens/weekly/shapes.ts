// What the console says of a week (src/toft/console/screens/weekly.py), a part at a time.
import type { Capture } from '../inbox/shapes'
import type { Task } from '../tasks/tasks'
import type { Failed as FailedRun } from '../today/shapes'

/** `total`: how many there are, shown or not. */
export interface Done { tasks: Task[]; total: number; dropped: number; hint?: string }
/** `steps`: its subtasks that are still to do, which are dropped with it. */
export interface OpenTask extends Task { steps: { id: string; edit: number }[] }
/** `time_block`: the day of the next one that the schedule has for it, when that plans it and its own day
 * doesn't: it has none then, or that went by. */
export interface PlannedTask extends Task { time_block: string | null }
export interface Open {
  /** Tasks with no day to come and no time block of the schedule, and captures that are not sorted. */
  to_decide: number
  tasks: OpenTask[]
  captures: Capture[]
  /** How many tasks count of which a half is lost, their title or all but that: they have no row, and
   * nobody knows that they are planned. */
  unlisted?: number
  /** Of a week before the last one: how many are not here, as they were made after it. */
  later?: number
  /** Those that are planned: how many, and the ones up to the day `last`. */
  planned: { last: string; total: number; tasks: PlannedTask[] }
  hint?: string
}
/** `versions`: how many of those days; 0 when only a draft of it was typed then. */
export interface Written {
  documents: { id: string; title: string; kind: string; new: boolean; versions: number; draft: boolean; written: string; status: string }[]
  total: number
  logs: { day: string; id: string }[]
  hint?: string
}
/** `still`: how many of them no later run made good. `refused`: calls that were refused as they were
 * typed, which are none of them; left out when there are none. */
/** `deleted`: that runs of the week were deleted, and when; nobody knows whether more of it failed. */
export interface Failed { runs: Omit<FailedRun, 'older'>[]; total: number; still: number; hint?: string; deleted?: string; refused?: number }

export interface Parts { done: Done; open: Open; written: Written; failed: Failed }
export type Name = keyof Parts
/** When the week was finished, and the document that its review is. It stays finished wherever that is
 * now: `there`, in the `trash`, `gone` for good; null when it is not known. */
export interface Finished { at: string; id: string; document: string | null; state: 'there' | 'trash' | 'gone' | null; until?: string; hint: string }
/** `over`: its last day has gone by. `finished`: null when it is not, and left out when it is not known;
 * so is `before`, the week before it, which is null in a level that held nothing then. */
export interface Week { week: string; first: string; last: string; over: boolean; finished?: Finished | null; before?: { week: string; finished: boolean; hint: string } | null }
/** What the finish of a week answers. */
export interface FinishDone { week: string; id: string; title: string }
/** One part of a week, as the server says it. */
export type Answer<N extends Name> = Week & { day: string; at: string; not_here?: string[]; not_whole?: string[] } & { [name in N]?: Parts[N] }
/** What Global says of a level: null for what is not known. */
export type Counts = Record<'done' | 'to_decide' | 'written' | 'failed' | 'still', number | null> & { finished: boolean | null }
