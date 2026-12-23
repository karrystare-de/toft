// Text that was typed and is kept nowhere but in the page: a reload or a closed window would lose
// it, so the browser asks first.
import { watch } from 'vue'

/** Have it ask while `unsaved` says so, for as long as the page lives. */
export function askBeforeLosing(unsaved: () => boolean): void {
  const ask = (event: BeforeUnloadEvent) => { event.preventDefault() }
  watch(unsaved, (now) => {
    if (now) window.addEventListener('beforeunload', ask)
    else window.removeEventListener('beforeunload', ask)
  }, { flush: 'sync' })
}
