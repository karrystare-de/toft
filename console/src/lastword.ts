// What a page says to the console as it goes, such as that a cursor can be closed or that a yes to
// production is over. A page that closes has no time to ask who is there, so the console proves
// itself again and again for as long as there is something to say (`recognise.ts`).
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { staySure } from './recognise'

/** Have `say` called as the browser's page goes: a closed tab, a reload, another address. `has`:
 * whether there is something that the console has to hear at once. `say` may come twice. */
export function useLastWord(has: () => boolean, say: () => void): void {
  // Edge ends a page now and then without a `pagehide`, so it is said at `beforeunload` already,
  // unless the browser asks: its reader may stay then. What makes it ask has a listener too, so
  // the one here is put behind them all.
  const last = (event: Event) => { if (!event.defaultPrevented) say() }
  const goes = () => window.addEventListener('beforeunload', last, { once: true })
  let rest: (() => void) | undefined
  const unwatch = watch(has, (on) => {
    rest?.()
    rest = on ? staySure(() => true) : undefined
    if (on) window.addEventListener('beforeunload', goes, { capture: true })
    else window.removeEventListener('beforeunload', goes, { capture: true })
  }, { flush: 'sync', immediate: true })
  onMounted(() => window.addEventListener('pagehide', say))
  onBeforeUnmount(() => {
    unwatch()
    rest?.()
    window.removeEventListener('beforeunload', goes, { capture: true })
    window.removeEventListener('pagehide', say)
  })
}
