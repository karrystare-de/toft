// What was typed in a run form and not run yet, by its level and form: a reader who comes to the
// form again, by whatever way, finds it. It is in the memory of the page that is open, never in the
// browser's storage, and holds nothing that is typed hidden (`keepable`).
import { inject, type InjectionKey } from 'vue'
import type { Values } from './form'

export const LEFT: InjectionKey<Map<string, Values>> = Symbol('what was typed in the forms that were left')

/** What was left in the form that `at` starts at `level`; `saved`: in that of a preset, when it was
 * saved, as one that was saved again since makes another call. */
export function useLeft(level: string, at: readonly string[], saved?: string | null) {
  const all = inject(LEFT, new Map<string, Values>())
  const key = JSON.stringify([level, at, saved ?? null])
  return {
    now: (): Values => all.get(key) ?? {},
    keep: (values: Values): void => { all.set(key, values) },
    drop: (): void => { all.delete(key) },
  }
}
