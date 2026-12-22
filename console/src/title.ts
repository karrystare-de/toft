// The name of what a page shows (a run's operation), for the browser tab, when the page has a
// better one than its screen's.
import { onBeforeUnmount, ref, watchEffect } from 'vue'

export const title = ref<string | null>(null)

/** Name the browser tab after what the page shows, while it is shown. */
export function useTitle(of: () => string | null | undefined): void {
  watchEffect(() => { title.value = of() ?? null })
  onBeforeUnmount(() => { title.value = null })
}
