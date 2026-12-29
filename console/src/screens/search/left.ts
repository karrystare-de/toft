// What was typed in a run form and not run yet, by its level and form: a reader who comes to the
// form again, by whatever way, finds it. It is in the memory of the page that is open, never in the
// browser's storage, and holds nothing that is typed hidden (`keepable`). What was started stays too, until
// it ended well, but run history has that: the browser asks before the page goes only for what was not.
import { inject, type InjectionKey, shallowReactive } from 'vue'
import type { Saving } from '../../drafts'
import type { Store } from '../../forms'
import { askBeforeLosing } from '../../unsaved'
import type { Values } from './form'

type Kept = Map<string, { values: Values; isSent: boolean }>
export const LEFT: InjectionKey<Kept> = Symbol('what was typed in the forms that were left')
/** What the whole console has of it: a new one for each. */
export function keepsLeft(): Kept {
  const all: Kept = shallowReactive(new Map())
  askBeforeLosing(() => [...all.values()].some(({ isSent }) => !isSent))
  return all
}

/** What one form keeps for who comes back to it. */
export interface Left extends Store<Values> {
  now: () => Values
  /** What is typed goes with the call that is about to be started. */
  saves?: () => Saving | null
}

/** What was left in the form that `at` starts at `level`; `saved`: in that of a preset, when it was
 * saved, as one that was saved again since makes another call. */
export function useLeft(level: string, at: readonly string[], saved?: string | null): Left & Required<Pick<Left, 'sent'>> {
  const all = inject(LEFT, new Map() as Kept)
  const key = JSON.stringify([level, at, saved ?? null])
  return {
    at: key,
    now: () => all.get(key)?.values ?? {},
    keep(values) {
      if (Object.keys(values).length) all.set(key, { values, isSent: false })
      else all.delete(key)
    },
    drop: () => { all.delete(key) },
    sent() {
      const was = all.get(key)
      const one = was?.isSent ? was : was && { ...was, isSent: true }
      if (one && one !== was) all.set(key, one)
      return () => { if (one && all.get(key) === one) all.delete(key) } // not what was typed since
    },
  }
}
