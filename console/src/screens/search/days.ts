// The date words of a call (`@yesterday`): which day each is, as the server works it out for the call
// that is typed now. What stands above Run is what the call has: a start sends it along, and starts
// nothing when it is no longer so. The page has no clock of its own for it, and asks again as long
// as it is open, as that may be over midnight.
import { computed, ref, shallowRef, watch } from 'vue'
import { inLevel, post } from '../../api'
import { usePoll } from '../../poll'
import { DRY_RUN } from './form'

export interface Days {
  /** The day they count from; `now`: the one it is on this computer. */
  today: string | null
  now: string | null
  dates: { name: string; word: string; day: string }[]
}
const EVERY = 30_000
const TYPING = 250 // a word is asked about once it is typed, not for each letter
const pause = (ms: number) => new Promise<void>((done) => { window.setTimeout(done, ms) })

/** `call`: what the form would send now, null for an operation that knows no date word. */
export function useDays(level: string, at: string[], call: () => Record<string, unknown> | null, savedAt: () => string | null | undefined) {
  const keyOf = (what: Record<string, unknown> | null) => (what ? JSON.stringify({ ...what, [DRY_RUN]: undefined }) : null) // a dry run has the same days
  const says = shallowRef<{ of: string | null; days: Days } | null>(null)
  /** Nothing was started, as they were others by then. */
  const moved = ref(false)
  const now = computed(() => keyOf(call()))
  watch(now, () => { moved.value = false })
  const ask = (params: Record<string, unknown>, signal: AbortSignal) =>
    post<Days>(inLevel(level, ...at, 'days'), { params, saved_at: savedAt() ?? undefined }, { signal })
  usePoll<{ of: string | null; days: Days } | null>({
    ask: async (signal) => {
      const what = call()
      return what && { of: keyOf(what), days: await ask(what, signal) }
    },
    got: (answer) => { says.value = answer },
    every: () => (says.value?.days.dates.length ? EVERY : null),
    whenShown: true, // it may be another day since
    turn: () => (says.value ? pause(TYPING) : undefined),
    key: () => now.value,
  })
  /** The days that the call `what` is started with: those that stand there, or asked for now when it
   * was typed a moment ago. Undefined when there are none to be had: the call then works them out. */
  async function settle(what: Record<string, unknown>): Promise<Days | undefined> {
    moved.value = false
    if (!call()) return undefined
    const of = keyOf(what)
    if (says.value?.of !== of) {
      try {
        says.value = { of, days: await ask(what, new AbortController().signal) }
      } catch {
        return undefined // the start itself says what is wrong
      }
    }
    return says.value?.days
  }
  /** The start said that they are others by now. */
  function change(what: Record<string, unknown>, days: Days): void {
    says.value = { of: keyOf(what), days }
    moved.value = true
  }
  /** Whether they are of what was typed before: the answer for what is typed now is on its way. */
  const old = computed(() => says.value?.of !== now.value)
  return { days: computed(() => says.value?.days ?? null), old, moved, settle, change }
}
