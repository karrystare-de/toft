// A week as its review shows it, a part at a time, as Today has its own (`../today/parts.ts`).
import { computed, watch } from 'vue'
import { inLevel } from '../../api'
import type { Place } from '../../drafts'
import { type PartOf, useCards, usePart } from '../today/parts'
import type { Answer, Name, Parts, Week } from './shapes'

/** Milliseconds until each is asked again: what is done here shows at once. */
const EVERY = 60_000
export const WORDS: Record<Name, string> = { done: 'tasks that got done', open: 'tasks still open', written: 'documents', failed: 'failed runs' }
/** Where the notes of a week are typed: they are a draft of its finish, of the week by its name. */
export const notesOf = (level: string, week: string): Place => ({ level, save: 'day.week_finish', of: week, name: `the notes of week ${numberOf(week)}` })
/** `2026-W51` → `51`. */
export const numberOf = (week: string): string => String(Number(week.slice(-2)))
export type Part<N extends Name> = PartOf<N, Parts[N], Answer<N>>

/** `asked`: `this`, or a week by its name. */
export function useWeek(level: string, asked: string) {
  const of = <N extends Name>(name: N): Part<N> => usePart<N, Parts[N], Answer<N>>(name, inLevel(level, 'review', asked, name), `the week: ${name}`, () => EVERY)
  const parts = { done: of('done'), open: of('open'), written: of('written'), failed: of('failed') }
  const { newest, today } = useCards(parts, WORDS)
  const week = computed(() => newest.value.told as Week | null)
  const finished = computed(() => week.value?.finished ?? null)
  // a new week began while the page was open: none of it is of the one before
  watch(() => week.value?.week, (now, was) => {
    if (was) for (const one of Object.values(parts)) if ((one.told as Week | null)?.week !== now) void one.now()
  }, { flush: 'sync' })
  const ask = (...names: Name[]): Promise<unknown> => Promise.all(names.map((name) => parts[name].now()))
  return { week, finished, today, parts, ask }
}
