// The yes to production of one page: the Scratch page's, or that to the names that a query's box offers. The
// console's server holds it (`src/toft/console/yeses.py`) and says for how long: this page has its id in its
// memory, shows until when it holds, and says when it is left. A yes is to one profile, so a page may have
// several.
import { computed, onBeforeUnmount, ref, shallowReactive, watch } from 'vue'
import { inLevel, post, sayLast } from '../../api'
import { useLastWord } from '../../lastword'
import type { Yes } from './shapes'

interface Held {
  id: string
  /** By this page's clock; null while the question waits for its yes. */
  until: number | null
  timer?: number
}

/** `ended` is told when a yes ends that nobody here ended: `itsTime`, or else its profile was changed
 * or the console started anew. `left` is told, as the page is left, which profiles were open. */
export function useYeses(level: string, ended: (profile: string, itsTime: boolean) => void, left: (open: string[]) => void) {
  const all = shallowReactive(new Map<string, Held>())
  const over = new Set<string>() // by its id: an answer that was on its way opens none of them again
  const at = inLevel(level, 'scratch', 'ask_again')

  function drop(profile: string): Held | undefined {
    const had = all.get(profile)
    clearTimeout(had?.timer)
    all.delete(profile)
    if (had) over.add(had.id)
    return had
  }
  /** What the server said of a yes with a run: it holds, it waits, or there is none. */
  function takes(profile: string, yes: Yes | null | undefined): void {
    if (yes && over.has(yes.id)) return
    const had = all.get(profile)
    if (had?.id === yes?.id) clearTimeout(had?.timer)
    else drop(profile)
    if (!yes) return
    const ms = yes.left_s === null ? null : yes.left_s * 1000
    all.set(profile, {
      id: yes.id, until: ms === null ? null : Date.now() + ms,
      timer: ms === null ? undefined : window.setTimeout(() => { drop(profile); ended(profile, true) }, ms),
    })
  }
  /** What it says of the yes `id` between the runs: `left_s` is null when it holds no more. */
  function hears(profile: string, id: string, left_s: number | null): void {
    const now = all.get(profile)
    if (now?.id !== id || now.until === null) return // another one was said meanwhile
    if (left_s !== null) return takes(profile, { id, left_s, holds_s: 0 })
    const itsTime = now.until - Date.now() < 1000 // two clocks that differ a little
    drop(profile)
    ended(profile, itsTime)
  }
  const idOf = (profile: string): string | undefined => all.get(profile)?.id
  const until = (profile: string): number | null => all.get(profile)?.until ?? null
  /** End it: the next run asks. The page asks from now on, also when the console does not answer. */
  async function end(profile: string): Promise<void> {
    const had = drop(profile)
    if (had) await post(at, { yes: had.id })
  }
  /** End them all, as the page is left; the profiles that were open. */
  function leave(): string[] {
    const open = [...all].filter(([, { until }]) => until !== null).map(([profile]) => profile)
    for (const profile of [...all.keys()]) sayLast(at, { yes: drop(profile)?.id })
    return open
  }
  useLastWord(() => all.size > 0, leave)
  onBeforeUnmount(() => left(leave()))
  return { takes, hears, idOf, until, end }
}
/** Until when a yes would hold that is said now, while its question stands: `holds` is for how many seconds, null
 * when nothing is asked. */
export function useUntil(holds: () => number | null) {
  const clock = ref(Date.now())
  let ticks: number | undefined
  watch(holds, (now) => {
    clearInterval(ticks)
    clock.value = Date.now()
    if (now !== null) ticks = window.setInterval(() => { clock.value = Date.now() }, 5000)
  })
  onBeforeUnmount(() => { clearInterval(ticks) })
  return computed(() => clock.value + (holds() ?? 0) * 1000)
}
