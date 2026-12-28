// What was opened last (Ctrl+K has it first while nothing is typed), by whatever way one came to it: the
// page of a thing says so itself, once, as soon as it knows which artifact it shows. That is no run. The
// pages of a runtime and of a scope know none, and would have to ask for it each time: those two count
// when Ctrl+K opens them (`isToldBy` in `address.ts`). The answer says whether the thing is pinned, for
// the Pin of its page (`PinButton.vue`).
import { type Ref, ref, shallowRef, watch } from 'vue'
import { inLevel, post } from '../../api'

/** `id`: of what the page shows, once that is known. A level that can't be changed keeps no such list,
 * which is no failure of the page: whether the thing is pinned is not known then. */
const visited = async (level: string, id: string): Promise<boolean | null> =>
  (await post<{ pinned?: boolean }>(inLevel(level, 'artifacts', id, 'visit')).then(({ pinned }) => !!pinned).catch(() => null))
/** What was pinned or unpinned last, by whichever page: the same thing may show on both sides of the window, and
 * a list of pins beside it. */
export const pinMoved = shallowRef<{ level: string; id: string } | null>(null)
export const tellVisit = (level: string, id: string): void => void visited(level, id)

export interface Visit {
  /** Whether the thing is pinned in this level; null until that is known. */
  pinned: Ref<boolean | null>
  /** Look again, after it was pinned or an undo. */
  look: () => Promise<void>
}
export function useVisit(level: string, id: () => string | null | undefined): Visit {
  const pinned = ref<boolean | null>(null)
  async function ask(): Promise<void> {
    const its = id()
    if (!its) return
    const said = await visited(level, its)
    if (id() === its) pinned.value = said
  }
  let mine: typeof pinMoved.value = null
  async function look(): Promise<void> {
    await ask()
    const its = id()
    if (its) pinMoved.value = mine = { level, id: its }
  }
  watch(id, () => { pinned.value = null; void ask() }, { immediate: true })
  watch(pinMoved, (one) => { if (one !== mine && one?.level === level && one.id === id()) void ask() })
  return { pinned, look }
}
