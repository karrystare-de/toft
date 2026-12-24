// A page, or a part of one, that is loaded when it is first shown: what opens the console does not
// wait for it, and no other page grows by it.
import { type Component, defineAsyncComponent } from 'vue'
import { Failure } from './api'

/** The component that is called `name` in what `load` imports: `lazily(() => import('./x/pages'), 'XPage')`. */
export function lazily<Name extends string, Shown extends Component>(load: () => Promise<Record<Name, Shown>>, name: Name): Shown {
  return defineAsyncComponent(async () => {
    const all = await load().catch(() => {
      throw new Failure({
        code: 'PAGE_NOT_LOADED',
        message: 'a part of the page could not be loaded, so it does not show here',
        hint: 'Reload the page. If the console was stopped, start it again with toft console.',
      })
    })
    return all[name]
  })
}
