// The name of what a page shows (a run's operation), for the browser tab and the page's own tab,
// when the page has a better one than its screen's.
import { inject, type InjectionKey, onBeforeUnmount, type Ref, ref, watchEffect } from 'vue'

export const title = ref<string | null>(null)
/** The title of the page beside it, for what is in there (`shell/SidePane.vue`). */
export const TITLE: InjectionKey<Ref<string | null>> = Symbol('the title of a page')

/** Name the tab after what the page shows, while it is shown. */
export function useTitle(of: () => string | null | undefined): void {
  const mine = inject(TITLE, title)
  watchEffect(() => { mine.value = of() ?? null })
  onBeforeUnmount(() => { mine.value = null })
}
