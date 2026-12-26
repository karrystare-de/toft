// What was opened last (Ctrl+K has it first while nothing is typed), by whatever way one came to it: the
// page of a thing says so itself, once, as soon as it knows which artifact it shows. That is no run. The
// pages of a runtime and of a scope know none, and would have to ask for it each time: those two count
// when Ctrl+K opens them (`isToldBy` in `address.ts`).
import { watch } from 'vue'
import { inLevel, post } from '../../api'

/** `id`: of what the page shows, once that is known. A level that can't be changed keeps no such list,
 * which is no failure of the page. */
export const tellVisit = (level: string, id: string): void => void post(inLevel(level, 'artifacts', id, 'visit')).catch(() => undefined)
export function useVisit(level: string, id: () => string | null | undefined): void {
  watch(id, (its) => { if (its) tellVisit(level, its) }, { immediate: true })
}
