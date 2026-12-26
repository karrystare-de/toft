// What the server says of a promote (`toft.console.screens.promote`).
import type { Issue } from '../../api'

/** Something the owner wrote in this level. */
export interface Thing {
  id: string
  type: string
  kind: string | null
  name: string
  description: string | null
  updated_at: string
}
export interface Listed {
  things: Thing[]
  /** Every type of thing that promote takes, and what several of it are called. */
  counts: { type: string; many: string; things: number }[]
  /** How many words the level has for the scan to look for. */
  words: number
}
/** A copy that was made before; without a name when it is gone since. */
export interface Past {
  id: string
  type: string | null
  name: string | null
  status: string
  kind: string | null
  made_at: string
  run_id: string
}
/** Something that gives the tenant away: `start` to `end` in the text of its part, in the whole
 * word from `first` to `last`. A credential is covered there. */
export interface Finding {
  part: string
  kind: string
  line: number
  start: number
  end: number
  first: number
  last: number
}
/** A text of a copy; null when it is too long to show. */
export interface Part {
  name: string
  text: string | null
  length: number
  findings: number
}
export interface Copy {
  id: string
  type: string
  kind: string | null
  original: string
  name: string
  name_problem: string | null
  problem: string | null
  leave_out: boolean
  /** The original as it was looked at, in a few letters. */
  seen: string
  /** How much was found in it; `findings` has the first ones. */
  count: number
  findings: Finding[]
  notes: string[]
  parts: Part[]
}
export interface Made {
  id: string
  copy: string
  name: string
}
/** How a dry run or a promote goes. */
export interface Call {
  ended: boolean
  run_id: string | null
  copied: number
  made: Made[]
  copies: Copy[]
  errors: Issue[]
  warnings: Issue[]
}
