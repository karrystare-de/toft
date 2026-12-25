// A page, or a part of one, that is loaded when it is first opened, so that the console's own file
// stays small and no other page waits for it. One that can't be had is among what the shell says it
// could not ask (`shell/NotAnswered.vue`), whose Try again loads it where it is: a reload would lose
// what is typed on other pages. A new visit tries again too.
import { type Component, defineComponent, h, onBeforeUnmount, shallowRef } from 'vue'
import { Failure } from './api'
import { failing } from './poll'
import { fromConsole } from './recognise'

const SOON = 200 // ms, before it is said that it is on its way

/** The component that `load` gives, as a view of a route or in a page. `part`: what it is in words,
 * where it is a part of a page: `the design space`. */
export function lazily(load: () => Promise<Component>, part?: string): Component {
  const what = part ?? 'the page'
  let loaded: Component | undefined // by any visit, for every one
  return defineComponent({
    name: 'LazyPage',
    inheritAttrs: false,
    setup(_, { attrs, slots }) {
      const component = shallowRef(loaded)
      const says = shallowRef('')
      const me = {}
      let left = false
      async function now(): Promise<void> {
        const soon = window.setTimeout(() => { says.value ||= `Opening ${what}…` }, SOON)
        try {
          loaded = await fromConsole(load)
          component.value = loaded
          failing.delete(me)
        } catch {
          if (left) return
          says.value = `Not loaded: ${what}. Why stands above.`
          failing.set(me, { now, failure: new Failure({
            code: 'PAGE_NOT_LOADED',
            message: `${what} could not be loaded`,
            hint: 'Try again. If the console was stopped, start it again with toft console, and use the page that opens. If toft was upgraded meanwhile, reload the page: what is typed and not saved is lost then.',
          }) })
        } finally {
          clearTimeout(soon)
        }
      }
      if (!loaded) void now()
      onBeforeUnmount(() => {
        left = true
        failing.delete(me)
      })
      const place = () => h('p', { class: 'muted', role: 'status' }, says.value)
      return () => (component.value ? h(component.value, attrs, slots) : !says.value ? null : part ? place() : h('section', { class: 'page' }, place()))
    },
  })
}
