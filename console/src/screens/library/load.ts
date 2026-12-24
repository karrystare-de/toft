// The pages of the library, which are loaded with the first of them that is opened, so that no
// other page waits for them.
import { type Component, defineAsyncComponent, h } from 'vue'
import NotLoaded from './NotLoaded.vue'

function page(name: 'LibraryPage' | 'FilePage'): Component {
  const loaded = defineAsyncComponent(async () => {
    try {
      return (await import('./pages'))[name] as Component
    } catch {
      return NotLoaded as Component
    }
  })
  // the router would have it load a page itself, and leaves the old one there when it does not come
  return { name, inheritAttrs: false, setup: (_props, { attrs }) => () => h(loaded, attrs) }
}
export const LibraryPage = page('LibraryPage')
export const FilePage = page('FilePage')
