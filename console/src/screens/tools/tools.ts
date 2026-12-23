// The list of screen 26, as `screens/tools.py` answers it: every operation a level may call by its
// name, and every kit, which is one too.
import { shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { ALONE, groupOf, KITS, wordsFor } from './groups'

/** Why an operation has no form here, where it starts instead (`alone`: by hand, without toft; in
 * `python`, in a `terminal`, or from the `runs` screen), and the words that start it. */
export interface NoForm { why: string; where: string; how: string | null }
export interface Tool {
  name: string
  help: string
  /** Its safety tier: S0 reads, S1 changes things, S2 asks twice. */
  tier: string
  /** Whether each call asks first: it deletes, replaces or stops something. */
  asks: boolean
  /** Where it runs: `main`, or `runtime` for a job. */
  in: string
  /** What a kit is about; null for an operation of toft's own. */
  kit: { title: string; tags: string[] } | null
  no_form: NoForm | null
}

export function useTools(level: () => string) {
  const tools = shallowRef<Tool[] | null>(null)
  useKept('tools', tools, true)
  const { failure } = usePoll<{ operations: Tool[] }>({
    ask: (signal) => get(inLevel(level(), 'tools'), {}, signal),
    got: (answer) => { tools.value = answer.operations },
    every: () => null,
  })
  return { tools, failure }
}

/** A kit that toft can't call yet: it changes nothing here, and reads nothing either. */
export const isAlone = (tool: Tool): boolean => groupOf(tool) === ALONE
export const shortOf = ({ name }: Pick<Tool, 'name'>): string => name.slice(name.indexOf('.') + 1)
export const isKit = (tool: Tool): boolean => [KITS, ALONE].includes(groupOf(tool))

/** What an operation does to what is there: how a list marks it, and in words. */
export function safetyOf({ tier, asks }: Pick<Tool, 'tier' | 'asks'>): { mark: '' | 'changes' | 'twice'; said: string } {
  if (tier === 'S2') return { mark: 'twice', said: 'asks twice' }
  if (tier === 'S0') return asks ? { mark: 'changes', said: 'asks first' } : { mark: '', said: 'reads' }
  return { mark: 'changes', said: 'changes things' }
}

/** What the list may be narrowed to (`does`). */
export const DOES_IT: Record<string, (tool: Tool) => boolean> = {
  reads: (tool) => !isAlone(tool) && !safetyOf(tool).mark,
  changes: (tool) => !isAlone(tool) && !!safetyOf(tool).mark,
}

const plain = (text: string) => ` ${text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ')} `
/** The tools each of `words` is in: in the short name before the rest of the name or a kit's
 * subjects, those before what its module is about, and that before its help. A kit without a form
 * comes after all that have one. */
export function matching(tools: readonly Tool[], words: readonly string[]): Tool[] {
  const rank = (tool: Tool): number | null => {
    const [low, short] = [tool.name.toLowerCase(), shortOf(tool).toLowerCase()]
    const [subjects, about, help] = [plain([tool.kit?.title, ...tool.kit?.tags ?? []].join(' ')), plain(wordsFor(tool)), plain(tool.help)]
    const places = words.map((word) => {
      const places = [short.startsWith(word), low.includes(word) || subjects.includes(` ${word}`), about.includes(` ${word}`), help.includes(` ${word}`)]
      return places.indexOf(true)
    })
    return places.includes(-1) ? null : Math.max(...places) + (isAlone(tool) ? 10 : 0)
  }
  return tools
    .map((tool) => ({ tool, at: rank(tool) }))
    .filter((one): one is { tool: Tool; at: number } => one.at !== null)
    .sort((a, b) => a.at - b.at) // else by name, as they came
    .map(({ tool }) => tool)
}
