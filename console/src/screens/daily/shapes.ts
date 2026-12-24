// What the console says of daily logs (src/toft/console/screens/daily.py). A day is as `days.ts`
// has one, by this computer's clock.

/** A line of the last log that is not ticked: its number there, and that of the one it stands under.
 * The log says it `times`; `key` tells it from every other, whatever comes before it there. */
export interface LogLine { line: number; text: string; under: number | null; times: number; key: string }
/** What of the last log can be carried over into today's. */
export interface Offer {
  id: string
  day: string
  /** Which text the lines are numbered in. */
  of: string
  /** Whether the reader picked some already, or left them all. */
  answered: boolean
  lines: LogLine[]
  /** How many more there are. */
  more: number
}
/** A day, its log when it has one, and the days around it. */
export interface Day {
  today: string
  day: string
  id: string | null
  title: string | null
  status: string | null
  /** Until when a log in the trash can be brought back. */
  restore_by: string | null
  /** The nearest days with a log. */
  previous: string | null
  next: string | null
  read_only: boolean
  days: { day: string; id: string | null }[]
  offer: Offer | null
}
export interface Started { id: string; day: string; made: boolean }
export interface Carried { carried: number; left: number; from: string | null; edit?: number; undo?: string | null; note?: string }
/** What an undo did: `stay` of the lines are there still. */
export interface TakenBack { removed: number; stay: number; edit: number; note?: string }
