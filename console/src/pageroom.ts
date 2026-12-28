// How much room a page has, which is not the window's: the menu and a page beside it take theirs. Under
// 1,000 px its filters stand behind one button (`PageFilters.vue`), at a place that the page gives
// (`FiltersPlace.vue`).
import { inject, type InjectionKey, onBeforeUnmount, provide, readonly, type Ref, ref, shallowRef, type ShallowRef, watch } from 'vue'

const ENOUGH = 1000 // px, for a column of filters beside the list
interface PageRoom {
  narrow: Readonly<Ref<boolean>>
  /** Where the button for its filters goes. */
  place: ShallowRef<HTMLElement | null>
}
const ROOM: InjectionKey<PageRoom> = Symbol('the room of the page')

/** The width of `pane`, with its scrollbar: that comes and goes with what the page shows, and what it shows
 * goes by the width. */
const widthOf = (pane: HTMLElement): number => pane.offsetWidth + (pane.matches('main') ? window.innerWidth - (document.documentElement.clientWidth || window.innerWidth) : 0)

export function useRoom(pane: () => HTMLElement | null | undefined): void {
  const narrow = ref(false)
  provide(ROOM, { narrow: readonly(narrow), place: shallowRef(null) })
  const measure = () => {
    const width = widthOf(pane() as HTMLElement)
    if (width) narrow.value = width < ENOUGH // 0: it is not drawn
  }
  let frame = 0
  // a frame later: what changes as it is told is a fault of the page to a browser
  const sized = new ResizeObserver(() => {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => { if (pane()) measure() })
  })
  watch(pane, (now) => {
    sized.disconnect()
    if (!now) return
    measure()
    sized.observe(now)
  }, { flush: 'post', immediate: true })
  onBeforeUnmount(() => {
    sized.disconnect()
    cancelAnimationFrame(frame)
  })
}
export const usePageRoom = (): PageRoom => inject(ROOM, () => ({ narrow: ref(false), place: shallowRef(null) }), true)

/** Shows the filters, where they stand behind their button: for a key that goes to one of them. */
export const SHOW_FILTERS: InjectionKey<() => Promise<void>> = Symbol('how the filters are opened')
