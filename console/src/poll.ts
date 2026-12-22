import { onBeforeUnmount, onMounted, ref, shallowReactive, shallowRef, watch } from 'vue'
import { type Failure, failureOf } from './api'

const AFTER_FAILURE = 5000 // ms, at least
const REST = 10 // a question that takes a second is asked every ten: at most a tenth of the time

interface Poll<T> {
  ask: (signal: AbortSignal) => Promise<T>
  got: (answer: T) => void
  /** Milliseconds until it is asked again; null: not until something changes. */
  every: () => number | null
  /** What the question depends on: it is asked again at once when this changes, and what was
   * asked before is dropped. */
  key?: () => unknown
}

/** Every poll on the page that got no answer the last time, by itself. The shell shows them all,
 * once (`shell/NotAnswered.vue`): a component needn't, and none fails unseen. */
export const failing = shallowReactive(new Map<object, { failure: Failure; now: () => Promise<void> }>())

/** Ask the server now and again while the component is on the page: never twice at once, and
 * not while nobody sees the page. */
export function usePoll<T>({ ask, got, every, key }: Poll<T>) {
  const failure = shallowRef<Failure | null>(null)
  const loading = ref(true) // nothing has come yet for the present key
  let timer: number | undefined
  let asked: AbortController | undefined
  let due = false // it was time while the page was hidden
  const me = {}

  async function now(): Promise<void> {
    clearTimeout(timer)
    asked?.abort()
    due = false
    const mine = (asked = new AbortController())
    const began = performance.now()
    let error: Failure | null = null
    try {
      const answer = await ask(mine.signal)
      if (mine.signal.aborted) return
      got(answer)
      if (mine.signal.aborted) return // it asked something else at once
    } catch (thrown) {
      if (mine.signal.aborted) return
      error = failureOf(thrown)
    }
    failure.value = error
    if (error) failing.set(me, { failure: error, now })
    else failing.delete(me)
    loading.value = false
    const wait = every()
    if (wait === null) return
    const rest = Math.max(wait, REST * (performance.now() - began), error ? AFTER_FAILURE : 0)
    timer = window.setTimeout(() => {
      if (every() === null) return // it was put off meanwhile
      if (document.hidden) due = true
      else void now()
    }, rest)
  }
  const seen = () => {
    if (!document.hidden && due) void now()
  }

  if (key) {
    watch(key, () => {
      loading.value = true
      void now()
    })
  }
  onMounted(() => {
    document.addEventListener('visibilitychange', seen)
    void now()
  })
  onBeforeUnmount(() => {
    document.removeEventListener('visibilitychange', seen)
    clearTimeout(timer)
    asked?.abort()
    failing.delete(me)
  })
  return { failure, loading, now }
}
