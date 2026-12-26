// Text that was typed and is kept nowhere but in the page: a reload or a closed window would lose
// it, so the browser asks first.
import { getCurrentScope, onScopeDispose, shallowReactive, watch } from 'vue'

/** Each that has such a text now. */
export const unsavedNow = shallowReactive(new Set<object>())

/** Have it ask while `unsaved` says so: for as long as the page lives, or the component that it is
 * called in, whose text goes with it. */
export function askBeforeLosing(unsaved: () => boolean): void {
  const ask = (event: BeforeUnloadEvent) => { event.preventDefault() }
  watch(unsaved, (now) => {
    if (now) window.addEventListener('beforeunload', ask)
    else window.removeEventListener('beforeunload', ask)
    unsavedNow[now ? 'add' : 'delete'](ask)
  }, { flush: 'sync' })
  if (!getCurrentScope()) return
  onScopeDispose(() => {
    window.removeEventListener('beforeunload', ask)
    unsavedNow.delete(ask)
  })
}
