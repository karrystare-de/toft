// What stays at the foot of the window over a list, as the bar for what is ticked does. How high it is stands in
// `--foot` on its page, and `style.css` keeps the rows clear of it by that, so no page has a number of its own
// for it. The notice, which is at the foot too, looks again where it stands as one comes, grows or goes.
import { onScopeDispose, ref, watch } from 'vue'

/** Goes up with each change of what stays there. */
export const footMoved = ref(0)
/** What `bar` gives stays at the foot of its page; null while nothing does. */
export function useFoot(bar: () => HTMLElement | null | undefined): void {
  let page: HTMLElement | null = null
  function measure(): void {
    const its = bar()
    page?.style.removeProperty('--foot')
    page = its?.closest<HTMLElement>('.page') ?? null
    if (its) page?.style.setProperty('--foot', `${its.offsetHeight}px`)
    footMoved.value += 1
  }
  const sized = new ResizeObserver(measure)
  watch(bar, (now) => {
    sized.disconnect()
    measure()
    if (now) sized.observe(now)
  }, { flush: 'post', immediate: true })
  onScopeDispose(() => { sized.disconnect() })
}
