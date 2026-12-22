import { type App, shallowRef } from 'vue'
import type { Router } from 'vue-router'

/** The last error the page itself threw: the page shows it (`App.vue`), so a part of it that
 * can't be drawn never just stays as it was. It goes when another page opens. */
export const broken = shallowRef<unknown>(null)

/** Put the page up once its address is read, so it never starts in another level than its own. */
export async function opened(app: App, router: Router): Promise<void> {
  const broke = (error: unknown) => {
    broken.value = error
    console.error(error)
  }
  app.config.errorHandler = broke
  const thrown = (event: ErrorEvent) => broke(event.error ?? event.message)
  const rejected = (event: PromiseRejectionEvent) => broke(event.reason)
  window.addEventListener('error', thrown)
  window.addEventListener('unhandledrejection', rejected)
  app.onUnmount(() => {
    window.removeEventListener('error', thrown)
    window.removeEventListener('unhandledrejection', rejected)
  })
  router.afterEach(() => { broken.value = null })
  app.use(router)
  await router.isReady()
  app.mount('#app')
}
