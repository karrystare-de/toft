// What is pinned in a level and what was opened last there (`artifacts.pages`), things and pages alike: one
// list of each, whoever shows some of it. What one of them shows, all know; and what one of them changes,
// each asks for again.
import { computed, onBeforeUnmount, shallowReactive } from 'vue'
import { get, inLevel } from './api'
import { usePoll } from './poll'

/** A thing by the id of its artifact, or a page by its address after the level, with its filters. */
export interface Kept {
  id: string | null
  page: string | null
  /** An artifact's type; else `screen`, `list` (one with a filter), `run`, `day`, `week`, `tenant`, `operation`. */
  type: string
  name: string
  status: string
  kind: string | null
  /** For good: it is in no list, and not in the trash. Only a pin of it is still here. */
  gone: boolean
  at: string
}
export interface Pin extends Kept {
  /** Given to a list with a filter, in place of its `title`. */
  own_name: string | null
  title: string
  /** From 1. */
  place: number
}
/** `day`: when, as this computer counts days. `pinned`: it is among the pins too. Only who asks `by_day` has such
 * a one, and the same page again on another day; else each is here once, at its newest time. */
export interface Recent extends Kept { day: string; pinned: boolean }
/** `opened`: how many there are `by_day`, whatever is asked for: what the line "All of them" leads to. */
export interface Pages { pins: Pin[]; recent: Recent[]; opened: number }

export type Thing<T extends Kept = Kept> = T & { id: string }
/** Those that are an artifact, as the pages that show no other have them: also a pin of one that is gone. */
export const thingsOf = <T extends Kept>(rows: readonly T[]): Thing<T>[] => rows.filter((one): one is Thing<T> => one.id !== null)
/** What one is, in a word; '' for one that went before this level kept that of a pin. */
export const sortOf = ({ kind, type }: { kind: string | null; type: string }): string => kind ?? (type === '-' ? '' : type)
/** What is to know of one before it is opened; '' for one in use. */
export const stateOf = ({ status, gone }: { status: string; gone?: boolean }): string => (gone ? 'gone' : status === 'active' ? '' : status)

const MOST = 100 // of Recent: all that is kept, as some lists have things alone, and those may be the last of them
const known = shallowReactive(new Map<string, Pages>()) // by the level
const users = new Set<{ level: () => string | null; now: () => Promise<void> }>()
/** Have whoever shows a level's lists ask for them again: something was pinned or opened. */
export const lookAgain = async (level: string): Promise<void> =>
  void (await Promise.all([...users].filter((one) => one.level() === level).map(({ now }) => now())))
/** For a test: a page that starts anew knows nothing. */
export const forgetPages = (): void => { known.clear() }

/** The lists of `level` (none in Global), at once when another has asked for them; null until they are known.
 * `again`: whether they are asked for now and again too, as another tab and a terminal change them. `own`: of
 * who shows itself what is wrong with them, and what the answer said besides. */
export function usePages(level: () => string | null, { again = false, own = 'failure' }: { again?: boolean; own?: 'failure' | 'all' } = {}) {
  const { now, failure, warnings } = usePoll<Pages | null>({
    ask: (signal) => {
      const of = level()
      return of === null ? Promise.resolve(null) : get<Pages>(inLevel(of, 'pages'), { limit: MOST }, signal)
    },
    got: (answer) => { if (answer) known.set(level() ?? '', answer) },
    every: () => (again ? 30_000 : null),
    key: () => level() ?? '',
    own,
  })
  const me = { level, now }
  users.add(me)
  onBeforeUnmount(() => { users.delete(me) })
  return { pages: computed(() => known.get(level() ?? '') ?? null), failure, warnings, now }
}
