// Operations by part of their name, as Ctrl+K and screen 4 list them.
import { get, inLevel } from '../../api'
import { folded } from '../../marks'

export interface Operation {
  name: string
  help: string
  /** Its safety tier: S0 runs in an archived level too. */
  tier: string
  /** Where it runs: `main`, or `runtime` for a job. */
  in: string
}

/** Text that starts with this looks for operations only. */
export const ONLY = '>'
export const onlyOperations = (typed: string): boolean => typed.trimStart().startsWith(ONLY)
/** What is looked for, without the sign. */
export const lookedFor = (typed: string): string =>
  (onlyOperations(typed) ? typed.trimStart().slice(1) : typed).trim()

export const askOperations = async (level: string, signal: AbortSignal): Promise<Operation[]> =>
  (await get<{ operations: Operation[] }>(inLevel(level, 'commands'), {}, signal)).operations

/** The operations each of `words` is in: in the name before in the help, and a name that starts
 * with the first word first. */
export function matching(operations: readonly Operation[], words: readonly string[]): Operation[] {
  const [first = ''] = words
  const rank = ({ name, help }: Operation): number | null => {
    const low = folded(name)
    if (words.every((word) => low.includes(word))) {
      return low.startsWith(first) || low.split('.')[1]?.startsWith(first) ? 0 : 1
    }
    // in the help a word counts from its start: `ord` is not in `words`
    const all = ` ${low} ${folded(help).replace(/[^\p{L}\p{N}]+/gu, ' ')}`
    return words.every((word) => low.includes(word) || all.includes(` ${word}`)) ? 2 : null
  }
  return operations
    .map((operation) => ({ operation, at: rank(operation) }))
    .filter((one): one is { operation: Operation; at: number } => one.at !== null)
    .sort((a, b) => a.at - b.at) // else by name, as they came
    .map(({ operation }) => operation)
}
