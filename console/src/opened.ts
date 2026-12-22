import type { App } from 'vue'
import type { Router } from 'vue-router'

/** Put the page up once its address is read, so it never starts in another level than its own. */
export async function opened(app: App, router: Router): Promise<void> {
  app.use(router)
  await router.isReady()
  app.mount('#app')
}
