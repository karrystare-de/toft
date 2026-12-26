import { createMemoryHistory, createRouter, createWebHistory, type Router, type RouteRecordRaw } from 'vue-router'
import GlobalPage from './shell/GlobalPage.vue'
import LaterPage from './shell/LaterPage.vue'
import OpeningPage from './shell/OpeningPage.vue'
import { GLOBAL, GROUPS, type Page, type Screen } from './screens'
import { followLeft } from './asleft'
import { followAnew } from './looking'
import { followMenu } from './menu'
import { followTabs, resumed, startsAt } from './tabs'
import { followVisits } from './visits'

const pagesOf = (screen: Screen, before: string, only: (page: Page) => boolean = () => true): RouteRecordRaw[] =>
  (screen.pages ?? []).filter(only).map(({ path, view, title }) => ({ path: `${before}/${path}`, component: view, props: true, meta: { title } }))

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

/** `/l/LEVEL/SCREEN...`, and `/global/SCREEN`. */
const routes = (): RouteRecordRaw[] => {
  const screens = GROUPS.flatMap((group) => group.screens)
  return [
    ...screens.flatMap(routesOf),
    // Global's own addresses begin with /global; a level's screen under it asks for a level
    ...(GLOBAL.pages ? pagesOf(GLOBAL, '') : [{ path: '/global', component: GlobalPage, meta: { title: 'Global' } }]),
    ...screens.flatMap(({ path, label, across }) => (across ? [{ path: `/global/${path}`, component: across, meta: { title: label } }] : [])),
    { path: '/global/queries', redirect: '/global/scratch' }, // as Queries was called there first
    ...screens.flatMap((screen) => pagesOf(screen, '/global', (page) => !!page.global)),
    { path: '/global/:path(.+)', component: GlobalPage, props: true, meta: { title: 'Global' } },
    { path: '/', component: OpeningPage },
    { path: '/:path(.*)', component: OpeningPage, props: { lost: true } },
  ]
}

/** The page's router: back and forward are the browser's own. */
export function newRouter(): Router {
  const router = createRouter({
    history: createWebHistory('/'),
    routes: routes(),
    scrollBehavior: (_to, _from, saved) => saved ?? { top: startsAt() },
  })
  const thenMenu = followMenu(router)
  followLeft(router)
  thenMenu()
  followAnew(router)
  followTabs(router)
  followVisits(router, resumed)
  return router
}

/** The router of the page beside it, with a history of its own. */
export function besideRouter(): Router {
  const router = createRouter({ history: createMemoryHistory('/'), routes: routes() })
  followLeft(router)
  followAnew(router)
  return router
}
