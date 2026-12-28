// What was opened last (Ctrl+K has it first while nothing is typed), by whatever way one came to it: the
// page of a thing says so itself, once, as soon as it knows which artifact it shows. That is no run. The
// pages of a runtime and of a scope know none, and would have to ask for it each time: those two count
// when Ctrl+K opens them (`isToldBy` in `address.ts`). The answer says whether the thing is pinned, for
// the Pin of its page (`PinButton.vue`).
import { type Ref, ref, watch } from 'vue'
import { inLevel, post } from '../../api'

/** `id`: of what the page shows, once that is known. A level that can't be changed keeps no such list,
 * which is no failure of the page. */
const visited = async (level: string, id: string): Promise<boolean> =>
  !!(await post<{ pinned?: boolean }>(inLevel(level, 'artifacts', id, 'visit')).catch(() => null))?.pinned
export const tellVisit = (level: string, id: string): void => void visited(level, id)

export interface Visit {
  /** Whether the thing is pinned in this level; null until that is known. */
  pinned: Ref<boolean | null>
  /** Look again, after it was pinned or an undo. */
  look: () => Promise<void>
}
export function useVisit(level: string, id: () => string | null | undefined): Visit {
  const pinned = ref<boolean | null>(null)
  async function look(): Promise<void> {
    const its = id()
    if (!its) return
    const said = await visited(level, its)
    if (id() === its) pinned.value = said
  }
  watch(id, () => { pinned.value = null; void look() }, { immediate: true })
  return { pinned, look }
}
