// What is picked for a project before it is made from a design: it stays while this tab is open, so
// a box that is closed, or whose call was refused, loses nothing.
import { reactive } from 'vue'

export interface Picked {
  /** Null: as the design has it. */
  name: string | null
  kind: string | null
  /** The questions that no task is made of, by their words: no two of a design say the same, and
   * the line of one may be another by the time it is sent. */
  out: string[]
  keep_stage: boolean
  /** The ids of those of personal's that are copied into the project's folder: none by itself. */
  bring: string[]
}
const kept = new Map<string, Picked>()
const keyOf = (level: string, design: string) => `${level} ${design}`

export function pickedFor(level: string, design: string): Picked {
  const picked = kept.get(keyOf(level, design)) ?? reactive<Picked>({ name: null, kind: null, out: [], keep_stage: false, bring: [] })
  kept.set(keyOf(level, design), picked)
  return picked
}
export const forget = (level: string, design: string): void => { kept.delete(keyOf(level, design)) }
