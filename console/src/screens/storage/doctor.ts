// Doctor in a level: what the last look found, and another one when the reader asks.
import { computed, nextTick, shallowRef, watch } from 'vue'
import { get, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import { attempt } from '../../notices'
import { usePoll } from '../../poll'
import { keepFound } from '../../shell/findings'
import { useKept } from '../../visits'
import { goesOn, howManyIn } from './look'
import { touched } from './scopes'
import type { Look } from './shapes'

export function useLook(level: string) {
  const look = shallowRef<Look | null>(null)
  const known = shallowRef(false)
  useKept('look', look)
  /** Whether some doctor has not ended yet. */
  const going = computed(() => !!look.value && (look.value.going || look.value.doctors.some(goesOn)))
  const { now } = usePoll<{ look: Look | null }>({
    ask: (signal) => get(inLevel(level, 'storage', 'doctor'), {}, signal),
    got: (answer) => {
      look.value = answer.look
      keepFound(level, answer.look)
      known.value = true
    },
    every: () => (going.value ? 1000 : 15_000),
    key: () => touched.value, // what a call that had the level to itself held up is asked again
    soon: () => going.value,
  })
  const { alone, making } = useOneAtATime()
  let once = crypto.randomUUID()
  /** Look again. One press is one look: one that got no answer is asked for again as itself. */
  const run = (): Promise<void> | undefined => {
    if (look.value?.going) return undefined
    return alone(async () => {
      if (!await attempt(() => post(inLevel(level, 'storage', 'doctor'), { once }))) return
      once = crypto.randomUUID()
      await now()
    })
  }
  /** Once no look runs, and none is being started. */
  const idle = () => new Promise<void>((ok) => {
    const stop = watch(() => !!look.value?.going || !!making.value, (is) => {
      if (is) return
      ok()
      void nextTick(() => stop())
    }, { immediate: true })
  })
  /** Look again for what was changed just now, which a look that runs already may have missed: it
   * is waited for. Done when the new look is. */
  async function again(): Promise<void> {
    await idle()
    await run()
    await idle()
  }
  const busy = computed(() => (look.value?.going ? 'Doctor is looking' : making.value && 'Doctor is starting'))
  const found = computed(() => look.value && howManyIn(look.value))
  return { look, known, going, busy, found, run, again }
}
