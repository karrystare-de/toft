// The names a field of an operation takes, as the CLI's completion has them: asked for once its
// reader is at it, and again as it is typed in. They are searched on the server, so a level with
// thousands gives the first that fit.
import { onBeforeUnmount, shallowRef } from 'vue'
import { get, inLevel } from '../../api'

interface Asked { level: string; operation: string; field: string; given: Record<string, unknown> }

export function useNames(of: () => Asked | null) {
  /** null until they were asked for. */
  const names = shallowRef<string[] | null>(null)
  let asking: AbortController | undefined
  let pause: number | undefined
  function suggest(typed: string, wait = 0): void {
    clearTimeout(pause)
    pause = window.setTimeout(async () => {
      asking?.abort()
      const asked = of()
      if (!asked) return
      const mine = (asking = new AbortController())
      const { level, operation, field, given } = asked
      const found = await get<{ names: string[] }>(
        inLevel(level, 'commands', operation, 'names'), { field, typed, given: JSON.stringify(given) }, mine.signal,
      ).catch(() => null) // a suggestion that can't be had is none: the field takes any text
      if (found && !mine.signal.aborted) names.value = found.names
    }, wait)
  }
  onBeforeUnmount(() => {
    clearTimeout(pause)
    asking?.abort()
  })
  return { names, suggest }
}
