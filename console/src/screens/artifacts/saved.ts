// What a level keeps for its reader: its saved views, what is pinned and what was opened last, as Ctrl+K
// has it too. The pages that show some of it ask for it here, once each.
import { computed, shallowRef, watch } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { TRASHES } from '../documents/shapes'
import type { Kept, Saved } from './shapes'
import { pinMoved } from './visit'

/** Not one that is gone for good: only the level that had it dropped its pin with it. */
const isThere = ({ status }: Kept): boolean => status !== 'missing'
export const pinnedOf = ({ pins }: Saved): Kept[] => pins.filter(isThere)
/** The `most` that were opened last; what is pinned stands above them already. */
export function openedOf(saved: Saved, most: number): Kept[] {
  const above = new Set(saved.pins.map(({ id }) => id))
  return saved.recent.filter((one) => isThere(one) && !above.has(one.id)).slice(0, most)
}

/** What is to know of one before it is opened; '' for one in use. What is in the trash is archived too, which
 * would say nothing of the way back. */
export const stateOf = ({ status, type, gone }: Pick<Kept, 'status' | 'type' | 'gone'>): string =>
  gone ? TRASHES[type] ? 'in the trash' : 'gone' : status === 'active' ? '' : status

export type SavedOfLevel = ReturnType<typeof useSaved>
/** `trash`: whether the list that shows the views has what is in the trash among the rest, as Artifacts has. */
export function useSaved(level: string, trash = true) {
  const saved = shallowRef<Saved>({ views: [], pins: [], recent: [] })
  useKept('views', saved)
  const ask = (signal?: AbortSignal) => get<Saved>(inLevel(level, 'views'), { counted: true, ...(trash ? {} : { trash: false }) }, signal)
  const { now } = usePoll<Saved>({ ask, got: (answer) => { saved.value = answer }, every: () => 30_000 })
  watch(pinMoved, () => void now())
  return {
    saved, ask, now,
    views: computed(() => [...saved.value.views].sort((a, b) => Number(b.pinned) - Number(a.pinned) || a.name.localeCompare(b.name))),
  }
}
