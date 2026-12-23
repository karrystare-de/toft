// The presets as something to run: the level's own and personal's, with what each asks for.
import { shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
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
export function givenEachTime({ operation, asks_for: asks }: PresetLine): string {
  if (!operation) return 'not saved whole'
  if (!asks) return 'can’t run now: open it to see why'
  if (!asks.length) return 'needs nothing more'
  return `you give ${[asks.slice(0, -1).join(', '), ...asks.slice(-1)].filter(Boolean).join(' and ')}`
}

/** The one that ran last first, and those that never ran, by name, after them. */
export const byUse = (presets: readonly PresetLine[]): PresetLine[] =>
  [...presets].sort((a, b) => (b.last_run_at ?? '').localeCompare(a.last_run_at ?? '') || a.name.localeCompare(b.name))
