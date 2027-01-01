// The saved views of a level, for the lists that open them. What is pinned and was opened last is in `pages.ts`.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import type { Saved } from './shapes'

export type SavedOfLevel = ReturnType<typeof useSaved>
/** `trash`: whether the list that shows the views has what is in the trash among the rest, as Artifacts has. */
export function useSaved(level: string, trash = true) {
  const saved = shallowRef<Saved>({ views: [] })
  useKept('views', saved)
  const ask = (signal?: AbortSignal) => get<Saved>(inLevel(level, 'views'), { counted: true, ...(trash ? {} : { trash: false }) }, signal)
  const { now } = usePoll<Saved>({ ask, got: (answer) => { saved.value = answer }, every: () => 30_000 })
  return {
    saved, ask, now,
    views: computed(() => [...saved.value.views].sort((a, b) => Number(b.pinned) - Number(a.pinned) || a.name.localeCompare(b.name))),
  }
}
