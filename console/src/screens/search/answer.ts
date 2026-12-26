// A call that was started, on a page that shows what it answers and has no form of its own for it.
import { shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { atOnce, saw, turn, useClaim } from '../../following'
import { usePoll } from '../../poll'
import type { Started } from './form'
import { awaited } from './started'

/** How the call that was begun last goes, and its answer once it ended: that is in this page alone.
 * A reader who leaves before is told of its end by the notice of every call (`following.ts`). */
export function useAnswer(level: () => string) {
  const call = shallowRef<string | null>(null)
  const now = shallowRef<Started | null>(null)
  const at = () => inLevel(level(), 'started', call.value ?? '')
  const running = () => !!call.value && !now.value?.ended
  useClaim(() => call.value)
  const { failure: lost } = usePoll<Started | null>({
    ask: async (signal) => (running() ? get<Started>(at(), {}, signal) : now.value),
    got: (answer) => {
      now.value = answer
      if (!answer?.ended || !call.value) return
      awaited.delete(at())
      saw(call.value)
    },
    every: (): number | null => (running() && lost.value?.code !== 'STARTED_NOT_FOUND' ? 1000 : null),
    turn: () => (running() ? now.value ? turn() : atOnce() : undefined),
    key: () => call.value,
    own: 'all',
  })
  function begin(id: string): void {
    now.value = null
    call.value = id
    awaited.add(at())
  }
  return { call, now, lost, begin }
}
