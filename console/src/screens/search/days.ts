// The date words of a call (`@yesterday`): which day each is, as the server works it out for the call
// that is typed now. What stands above Run is what the call has: a start sends it along, and starts
// nothing when it is no longer so, or when none stood there. The page has no clock of its own for it,
// and asks again as long as it is open, as that may be over midnight.
import { computed, ref, shallowRef, watch } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../../api'
import type { DayOfWord } from '../../components/DayWords.vue'
import { usePoll } from '../../poll'
import { DRY_RUN } from './form'

export interface Days {
  /** The day they count from; `now`: the one it is on this computer. */
  today: string | null
  now: string | null
  dates: DayOfWord[]
}
const EVERY = 30_000
const AFTER_FAILURE = 5000
const TYPING = 250 // a word is asked about once it is typed, not for each letter
const pause = (ms: number) => new Promise<void>((done) => { window.setTimeout(done, ms) })

/** `call`: what the form would send now, null for an operation that knows no date word. */
export function useDays(level: string, at: string[], call: () => Record<string, unknown> | null, savedAt: () => string | null | undefined) {
  const keyOf = (what: Record<string, unknown> | null) => (what ? JSON.stringify({ ...what, [DRY_RUN]: undefined }) : null) // a dry run has the same days
  const says = shallowRef<{ of: string | null; days: Days } | null>(null)
  /** Nothing was started, as they were others by then, or stood nowhere. */
  const moved = ref(false)
  /** Why they can't be read now: nothing starts then either. */
  const failed = shallowRef<Failure | null>(null)
  const now = computed(() => keyOf(call()))
  watch(now, () => { moved.value = false })
  async function ask(params: Record<string, unknown>, signal: AbortSignal): Promise<Days> {
    try {
      const days = await post<Days>(inLevel(level, ...at, 'days'), { params, saved_at: savedAt() ?? undefined }, { signal })
      failed.value = null
      return days
    } catch (error) {
      if (!signal.aborted) failed.value = failureOf(error)
      throw error
    }
  }
  usePoll<{ of: string | null; days: Days } | null>({
    ask: async (signal) => {
      const what = call()
      return what && { of: keyOf(what), days: await ask(what, signal) }
    },
    got: (answer) => { says.value = answer },
    every: () => (failed.value ? AFTER_FAILURE : says.value?.days.dates.length ? EVERY : null),
    whenShown: true, // it may be another day since
    turn: () => (says.value ? pause(TYPING) : undefined),
    key: () => now.value,
    own: 'failure', // it is said where the days would stand
  })
  /** The days that the call `what` is started with: those that stand there, or asked for now when it
   * was typed a moment ago. Undefined when there are none to be had: the start then gives them, or
   * says why not, and starts nothing. */
  async function settle(what: Record<string, unknown>): Promise<Days | undefined> {
    moved.value = false
    if (!call()) return undefined
    const of = keyOf(what)
    if (says.value?.of !== of) {
      try {
        says.value = { of, days: await ask(what, new AbortController().signal) }
      } catch {
        return undefined
      }
    }
    return says.value?.days
  }
  /** The start said what they are by now. */
  function change(what: Record<string, unknown>, days: Days): void {
    says.value = { of: keyOf(what), days }
    failed.value = null
    moved.value = true
  }
  /** Whether they are of what was typed before: the answer for what is typed now is on its way. */
  const old = computed(() => says.value?.of !== now.value)
  return { days: computed(() => says.value?.days ?? null), old, moved, failed, settle, change }
}
