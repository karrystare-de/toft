// The presets as something to run: the level's own and personal's, with what each asks for.
import { shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { saidOf } from '../../text'
import { useKept } from '../../visits'
import type { PresetLine } from '../runs/shapes'

export function usePresets(level: () => string) {
  const presets = shallowRef<PresetLine[] | null>(null)
  useKept('presets', presets, true)
  const { now } = usePoll<{ presets: PresetLine[] }>({
    ask: (signal) => get(inLevel(level(), 'presets'), {}, signal),
    got: (answer) => { presets.value = answer.presets },
    every: () => 5000,
  })
  return { presets, now }
}

/** Whether it is one of personal's, seen from a tenant: read there, and copied to run. */
export const isPersonals = ({ name }: Pick<PresetLine, 'name'>): boolean => name.startsWith('personal:')

/** What a run of it takes: `you give name and binds`. */
export function givenEachTime(one: PresetLine): string {
  const { operation, asks_for: asks } = one
  if (!operation) return 'not saved whole'
  if (!asks) return 'can’t run now: open it to see why'
  if (runsAsItIs(one)) return 'needs nothing more'
  const give = asks.length ? [`you give ${[asks.slice(0, -1).join(', '), ...asks.slice(-1)].filter(Boolean).join(' and ')}`] : []
  return [...give, ...Object.entries(one.wrong).map(([name, value]) => `${name}: ${saidOf(value)} is taken no longer`)].join(' · ')
}
/** Whether a run of it needs nothing given: no param it asks for, and none with a value that is taken no longer. */
export const runsAsItIs = ({ asks_for: asks, wrong }: PresetLine): boolean => !asks?.length && !Object.keys(wrong).length

/** The one that ran last first, and those that never ran, by name, after them. */
export const byUse = (presets: readonly PresetLine[]): PresetLine[] =>
  [...presets].sort((a, b) => (b.last_run_at ?? '').localeCompare(a.last_run_at ?? '') || a.name.localeCompare(b.name))
