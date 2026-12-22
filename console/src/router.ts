import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import GlobalPage from './shell/GlobalPage.vue'
import LaterPage from './shell/LaterPage.vue'
import OpeningPage from './shell/OpeningPage.vue'
import { GLOBAL, GROUPS, type Screen } from './screens'
import { followVisits } from './visits'

const pagesOf = (screen: Screen, before: string): RouteRecordRaw[] =>
  (screen.pages ?? []).map(({ path, view, title }) => ({ path: `${before}/${path}`, component: view, props: true, meta: { title } }))

function routesOf(screen: Screen): RouteRecordRaw[] {
  if (!screen.pages) {
    return [{
      path: `/l/:level/${screen.path}`,
      component: LaterPage,
      props: ({ params }) => ({ ...params, screen }),
      meta: { title: screen.label },
    }]
  }
  return pagesOf(screen, '/l/:level')
}

/** `/l/LEVEL/SCREEN...`, and `/global/SCREEN`; back and forward are the browser's own. */
export function newRouter() {
  const router = createRouter({
    history: createWebHistory('/'),
    routes: [
      ...GROUPS.flatMap((group) => group.screens.flatMap(routesOf)),
      // Global's own addresses begin with /global; a level's screen under it asks for a level
      ...(GLOBAL.pages ? pagesOf(GLOBAL, '') : [{ path: '/global', component: GlobalPage, meta: { title: 'Global' } }]),
      { path: '/global/:path(.+)', component: GlobalPage, props: true, meta: { title: 'Global' } },
      { path: '/', component: OpeningPage },
      { path: '/:path(.*)', component: OpeningPage, props: { lost: true } },
    ],
    scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
  })
  followVisits(router)
  return router
}
