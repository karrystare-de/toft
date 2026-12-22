import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import GlobalPage from './shell/GlobalPage.vue'
import LaterPage from './shell/LaterPage.vue'
import OpeningPage from './shell/OpeningPage.vue'
import { GROUPS, type Screen } from './screens'

function routesOf(screen: Screen): RouteRecordRaw[] {
  if (!screen.pages) {
    return [{
      path: `/l/:level/${screen.path}`,
      component: LaterPage,
      props: ({ params }) => ({ ...params, screen }),
      meta: { title: screen.label },
    }]
  }
  return screen.pages.map(({ path, view, title }) => ({
    path: `/l/:level/${path}`, component: view, props: true, meta: { title },
  }))
}

/** `/l/LEVEL/SCREEN...`, and `/global/SCREEN`; back and forward are the browser's own. */
export const newRouter = () =>
  createRouter({
    history: createWebHistory('/'),
    routes: [
      ...GROUPS.flatMap((group) => group.screens.flatMap(routesOf)),
      { path: '/global/:path(.*)?', component: GlobalPage, props: true, meta: { title: 'Global' } },
      { path: '/', component: OpeningPage },
      { path: '/:path(.*)', component: OpeningPage, props: { lost: true } },
    ],
    scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
  })
